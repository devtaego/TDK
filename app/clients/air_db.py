"""팀 AIR 데이터베이스(Supabase Postgres, 스키마 air) 읽기 전용 조회.

데이터 파이프라인(data_analysis 브랜치)이 채우는 표를 음성 답변에 쓴다.
- 예정 일정: air.event_versions (stage='scheduled') + air.events.case_key
- 일정이 종목에 주는 영향: air.event_instrument_impacts → air.event_sector_impact_profiles (업종 반응, 별점)
- 기준금리: air.economic_observations (BOK_BASE_RATE)
- 이상치 판정: air.anomaly_signals (흐름 5 종가·흐름 6 장중), 판정 대상 air.anomaly_universe, 종목별 β·평소 변동폭 air.intraday_baselines
- 환율·국고채: air.economic_observations (ECOS 일별 시장 지표)

air 스키마는 RLS로 anon 접근이 막혀 있어 서버 측 자격으로만 읽는다. 두 가지 길이 있다.
- AIR_DATABASE_URL(Postgres 연결 문자열)이 있으면 읽기 전용 트랜잭션으로 SQL 조회
- 없으면 SUPABASE_URL + SUPABASE_KEY(서버용 secret 키)로 PostgREST GET 조회 (backend 브랜치 방식)
어느 쪽이든 쓰기는 하지 않는다. REST 쪽은 GET만 부른다.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta

import httpx

from ..config import settings

log = logging.getLogger("air.air_db")

# 일정 키(KR:<기관>:<지표>:...)의 3번째 칸 → 음성에 읽을 이름. 정본은 flows/02-calendar-sync/schedule_family.py
INDICATOR_NAME = {
    "RATE_DECISION": "한국은행 기준금리 결정", "RATE_MEETING": "한국은행 기준금리 결정",
    "CPI": "소비자물가 발표", "PPI": "생산자물가 발표", "GDP": "국내총생산 발표",
    "GNI": "국민소득 발표", "BOP": "국제수지 발표", "M2": "통화량 발표",
}

UPCOMING_SQL = """
select coalesce(ev.scheduled_date, ev.announced_date) as d, e.case_key, ev.title, ev.type_code,
       i.symbol, s.name as sector, x.impact_score, x.impact_basis,
       p.estimate_status, p.sample_count, p.relative_reaction, p.mean_signed_car_bps
  from air.event_versions ev
  join air.events e on e.event_id = ev.event_id
  left join air.event_instrument_impacts x
         on x.event_version_id = ev.event_version_id and x.horizon = '1d'
        and x.instrument_id in (select instrument_id from air.instruments where symbol = any($3::text[]))
  left join air.instruments i on i.instrument_id = x.instrument_id
  left join air.instrument_classifications c
         on c.instrument_id = i.instrument_id and c.scheme = 'KRX_SECTOR_INDEX'
        and c.valid_to is null and c.known_to is null
  left join air.entities s on s.entity_id = c.entity_id
  left join air.event_sector_impact_profiles p on p.profile_id = x.profile_id
 where ev.stage = 'scheduled' and e.merged_into_event_id is null
   and ev.revision_no = (select max(v2.revision_no) from air.event_versions v2 where v2.event_id = ev.event_id)
   and ev.scheduled_date between $1 and $2
   and e.case_key like 'KR:%'
 order by d, e.case_key, i.symbol
"""

BASE_RATE_SQL = """
with o as (
  select period_end, value from air.economic_observations
   where series_id = 'BOK_BASE_RATE' order by period_end desc limit 400
)
select (select value from o order by period_end desc limit 1) as now,
       (select period_end from o order by period_end desc limit 1) as asof,
       (select value from o where value <> (select value from o order by period_end desc limit 1)
         order by period_end desc limit 1) as before,
       (select min(period_end) from o where period_end > coalesce(
          (select max(period_end) from o where value <> (select value from o order by period_end desc limit 1)),
          date '1900-01-01')) as since
"""

ANOMALY_COLS = ("signal_id,trade_date,direction,signal_scope,bar_time,time_bucket,z_score,raw_return,stock_return,"
                "excess_return,index_code,index_return,beta,threshold_on,baseline_scale,param_version,judged_at")
ANOMALY_SQL = """
select i.symbol, """ + ",".join("a." + c for c in ANOMALY_COLS.split(",")) + """
  from air.anomaly_signals a join air.instruments i on i.instrument_id = a.instrument_id
 where i.symbol = any($1::text[]) and a.trade_date >= $2 and a.signal_kind = 'price'
 order by a.trade_date desc, abs(a.z_score) desc
"""
# 데이터팀 판정 대상 종목 (마이그레이션 28), 종목별 β·평소 변동폭 (21·29), 그날 판정이 올라왔나
UNIVERSE_SQL = "select symbol from air.anomaly_universe where universe = 'kospi_common'"
BASELINE_SQL = """
select b.beta, b.sigma_daily, b.daily_median, b.data_asof, b.last_day
  from air.intraday_baselines b join air.instruments i on i.instrument_id = b.instrument_id
 where i.symbol = $1 and b.data_asof < $2 and b.data_asof >= $3
 order by b.data_asof desc, b.computed_at desc limit 1
"""
RAN_SQL = """
select 1 from air.anomaly_signals
 where trade_date = $1 and signal_scope = $2 and signal_kind = 'price' and param_version not like 'approx%' limit 1
"""

_pool = None
_lock = asyncio.Lock()


async def _get_pool(dsn: str):
    global _pool
    async with _lock:
        if _pool is None:
            import asyncpg  # 선택 의존성: DB를 안 쓰면 설치하지 않아도 된다

            _pool = await asyncpg.create_pool(
                dsn, min_size=0, max_size=3, command_timeout=8,
                statement_cache_size=0,  # Supabase 풀러(트랜잭션 모드)와 호환
                server_settings={"default_transaction_read_only": "on", "application_name": "air-voice"},
            )
    return _pool


async def _fetch(dsn: str, sql: str, *args) -> list[dict]:
    pool = await _get_pool(dsn)
    async with pool.acquire() as conn:
        return [dict(r) for r in await conn.fetch(sql, *args)]


def _f(v):
    return None if v is None else float(v)


def group_events(rows: list[dict]) -> list[dict]:
    """조회 행(일정 × 종목)을 일정 단위로 묶는다."""
    out: dict[str, dict] = {}
    for r in rows:
        ind = (r["case_key"].split(":") + ["", "", ""])[2]
        ev = out.setdefault(r["case_key"], {
            "date": r["d"], "case_key": r["case_key"], "indicator": ind,
            "title": INDICATOR_NAME.get(ind, r["title"]), "official_title": r["title"],
            "type_code": r["type_code"], "impacts": [],
        })
        if r.get("symbol"):
            ev["impacts"].append({
                "code": r["symbol"], "sector": (r.get("sector") or "").split(" (")[0],
                "stars": _f(r.get("impact_score")), "status": r.get("estimate_status") or "",
                "samples": r.get("sample_count") or 0, "reaction": _f(r.get("relative_reaction")),
                "mean_car_bps": _f(r.get("mean_signed_car_bps")),
            })
    return list(out.values())


async def upcoming_events(dsn: str, codes: list[str], start: date, end: date) -> list[dict]:
    if not dsn:
        return group_events(await _rest_upcoming_rows(codes, start, end))
    rows = await _fetch(dsn, UPCOMING_SQL, start, end, codes)
    return group_events(rows)


async def base_rate(dsn: str) -> dict | None:
    rows = await _fetch(dsn, BASE_RATE_SQL) if dsn else [await _rest_base_rate_row()]
    if not rows or rows[0]["now"] is None:
        return None
    r = rows[0]
    return {"rate": float(r["now"]), "asof": r["asof"], "before": _f(r["before"]), "since": r["since"]}


# 이상치 판정 숫자 열 (수익률은 비율: 0.0607 = 6.07%)
_NUM_COLS = ("z_score", "raw_return", "stock_return", "excess_return", "index_return", "beta",
             "threshold_on", "baseline_scale")


def _anomaly_row(r: dict) -> dict:
    x = dict(r)
    x |= {k: _f(r.get(k)) for k in _NUM_COLS}
    td = r["trade_date"]
    x["trade_date"] = td if isinstance(td, date) else date.fromisoformat(str(td)[:10])
    x["signal_scope"] = r.get("signal_scope") or "close"
    x["bar_time"] = str(r["bar_time"])[:5] if r.get("bar_time") else None
    return x


async def anomalies(dsn: str, codes: list[str], since: date) -> list[dict]:
    """air.anomaly_signals: 흐름 5(signal_scope='close', 종가·시장모형 β)·흐름 6('intraday', 5분봉) 판정.
    데이터팀 판정이 정본이고, 서버 자체 판정(analysis/anomaly.py)은 팀 판정이 없을 때만 쓴다. 원인은 판정에 들어 있지 않다."""
    rows = await _fetch(dsn, ANOMALY_SQL, codes, since) if dsn else await _rest_anomaly_rows(codes, since)
    out = [_anomaly_row(r) for r in rows]
    out.sort(key=lambda r: (r["trade_date"], abs(r["z_score"] or 0)), reverse=True)
    return out


async def anomaly_universe(dsn: str) -> set[str]:
    """데이터팀이 이상 변동을 판정하는 종목코드 (코스피 보통주 약 790개)."""
    if dsn:
        return {r["symbol"] for r in await _fetch(dsn, UNIVERSE_SQL)}
    async with _rest_client() as http:
        return {r["symbol"] for r in await _Rest(http).get("anomaly_universe", [
            ("select", "symbol"), ("universe", "eq.kospi_common")])}


async def anomaly_baseline(dsn: str, code: str, day: date) -> dict | None:
    """air.intraday_baselines: day 판정에 쓸 β·평소 변동폭 (day 전날까지 자료로 만든 가장 최근 것). 없으면 None.
    2주 넘게 갱신되지 않았거나 거래가 멈춘 종목(last_day 가 data_asof 보다 이르다)의 값은 쓰지 않는다."""
    oldest = day - timedelta(days=14)
    if dsn:
        rows = await _fetch(dsn, BASELINE_SQL, code, day, oldest)
    else:
        async with _rest_client() as http:
            rows = await _Rest(http).get("intraday_baselines", [
                ("select", "beta,sigma_daily,daily_median,data_asof,last_day,instruments!inner(symbol)"),
                ("instruments.symbol", f"eq.{code}"), ("data_asof", f"lt.{day}"), ("data_asof", f"gte.{oldest}"),
                ("order", "data_asof.desc,computed_at.desc"), ("limit", "1")])
    if not rows or str(rows[0]["last_day"])[:10] != str(rows[0]["data_asof"])[:10]:
        return None
    return {k: float(rows[0][k] or 0) for k in ("beta", "sigma_daily", "daily_median")}


async def anomaly_ran(dsn: str, day: date, scope: str) -> bool:
    """그날 데이터팀 판정(scope: close·intraday)이 올라왔나. 손으로 넣은 근사값(approx…)은 세지 않는다.
    shortcut: 표에 이상 변동만 있어 한 건도 없던 날은 '안 돌았다'로 본다. 팀이 실행 기록 표를 올리면 바꾼다."""
    if dsn:
        return bool(await _fetch(dsn, RAN_SQL, day, scope))
    async with _rest_client() as http:
        return bool(await _Rest(http).get("anomaly_signals", [
            ("select", "signal_id"), ("trade_date", f"eq.{day}"), ("signal_scope", f"eq.{scope}"),
            ("signal_kind", "eq.price"), ("param_version", "not.like.approx*"), ("limit", "1")]))


# ----- Supabase REST (PostgREST) 읽기: AIR_DATABASE_URL이 없을 때. 위 SQL과 같은 행 모양을 만든다 -----

class _Rest:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http

    async def get(self, table: str, params: list[tuple[str, str]]) -> list[dict]:
        r = await self.http.get("/" + table, params=params)
        r.raise_for_status()
        return r.json()


def _rest_client() -> httpx.AsyncClient:
    key = settings.supabase_key
    return httpx.AsyncClient(
        base_url=settings.supabase_url.rstrip("/") + "/rest/v1", timeout=10,
        headers={"apikey": key, "Authorization": "Bearer " + key, "Accept-Profile": "air"},
    )


def _in(values) -> str:
    return "in.(" + ",".join(f'"{v}"' for v in values) + ")"


def _d(v) -> date | None:
    return date.fromisoformat(v[:10]) if v else None


async def _rest_upcoming_rows(codes: list[str], start: date, end: date) -> list[dict]:
    async with _rest_client() as http:
        db = _Rest(http)
        vers = await db.get("event_versions", [
            ("select", "event_version_id,event_id,revision_no,title,type_code,scheduled_date,announced_date"),
            ("stage", "eq.scheduled"), ("scheduled_date", f"gte.{start}"), ("scheduled_date", f"lte.{end}")])
        if not vers:
            return []
        ev_ids = sorted({v["event_id"] for v in vers})
        # 사건마다 가장 최근 버전만 (기간 밖 버전까지 포함해 비교: SQL의 max(revision_no)와 같게)
        latest: dict[str, int] = {}
        for v in await db.get("event_versions", [("select", "event_id,revision_no"), ("event_id", _in(ev_ids))]):
            latest[v["event_id"]] = max(latest.get(v["event_id"], 0), v["revision_no"])
        events = {e["event_id"]: e for e in await db.get("events", [
            ("select", "event_id,case_key,merged_into_event_id"), ("event_id", _in(ev_ids))])}
        vers = [v for v in vers if v["revision_no"] == latest.get(v["event_id"])
                and (e := events.get(v["event_id"])) and e["merged_into_event_id"] is None
                and (e["case_key"] or "").startswith("KR:")]
        if not vers:
            return []

        impacts, sym, sector, prof = {}, {}, {}, {}
        if codes:
            sym = {i["instrument_id"]: i["symbol"] for i in await db.get("instruments", [
                ("select", "instrument_id,symbol"), ("symbol", _in(codes))])}
        if sym:
            for x in await db.get("event_instrument_impacts", [
                    ("select", "event_version_id,instrument_id,impact_score,impact_basis,profile_id"),
                    ("horizon", "eq.1d"), ("event_version_id", _in([v["event_version_id"] for v in vers])),
                    ("instrument_id", _in(sym))]):
                impacts.setdefault(x["event_version_id"], []).append(x)
            cls = await db.get("instrument_classifications", [
                ("select", "instrument_id,entity_id"), ("scheme", "eq.KRX_SECTOR_INDEX"),
                ("valid_to", "is.null"), ("known_to", "is.null"), ("instrument_id", _in(sym))])
            if cls:
                names = {e["entity_id"]: e["name"] for e in await db.get("entities", [
                    ("select", "entity_id,name"), ("entity_id", _in({c["entity_id"] for c in cls}))])}
                sector = {c["instrument_id"]: names.get(c["entity_id"]) for c in cls}
            pids = {x["profile_id"] for xs in impacts.values() for x in xs if x.get("profile_id")}
            if pids:
                prof = {p["profile_id"]: p for p in await db.get("event_sector_impact_profiles", [
                    ("select", "profile_id,estimate_status,sample_count,relative_reaction,mean_signed_car_bps"),
                    ("profile_id", _in(pids))])}

    rows = []
    for v in vers:
        base = {"d": _d(v["scheduled_date"]) or _d(v["announced_date"]), "case_key": events[v["event_id"]]["case_key"],
                "title": v["title"], "type_code": v["type_code"]}
        xs = impacts.get(v["event_version_id"]) or [None]
        for x in xs:
            p = prof.get(x["profile_id"], {}) if x else {}
            rows.append({**base, "symbol": sym.get(x["instrument_id"]) if x else None,
                         "sector": sector.get(x["instrument_id"]) if x else None,
                         "impact_score": x["impact_score"] if x else None, "impact_basis": x["impact_basis"] if x else None,
                         "estimate_status": p.get("estimate_status"), "sample_count": p.get("sample_count"),
                         "relative_reaction": p.get("relative_reaction"), "mean_signed_car_bps": p.get("mean_signed_car_bps")})
    rows.sort(key=lambda r: (r["d"], r["case_key"], r["symbol"] or ""))
    return rows


async def _rest_base_rate_row() -> dict:
    """BASE_RATE_SQL과 같은 계산: 지금 값, 기준일, 직전에 다른 값, 지금 값이 시작된 날."""
    async with _rest_client() as http:
        obs = await _Rest(http).get("economic_observations", [
            ("select", "period_end,value"), ("series_id", "eq.BOK_BASE_RATE"),
            ("order", "period_end.desc"), ("limit", "400")])
    if not obs:
        return {"now": None}
    now, asof = obs[0]["value"], _d(obs[0]["period_end"])
    changed = next((o for o in obs if o["value"] != now), None)
    after = [_d(o["period_end"]) for o in obs if changed is None or _d(o["period_end"]) > _d(changed["period_end"])]
    return {"now": now, "asof": asof, "before": changed["value"] if changed else None, "since": min(after) if after else None}


_anomaly_denied = False


async def _rest_anomaly_rows(codes: list[str], since: date) -> list[dict]:
    global _anomaly_denied
    if _anomaly_denied or not codes:
        return []
    async with _rest_client() as http:
        db = _Rest(http)
        sym = {i["instrument_id"]: i["symbol"] for i in await db.get("instruments", [
            ("select", "instrument_id,symbol"), ("symbol", _in(codes))])}
        if not sym:
            return []
        try:
            rows = await db.get("anomaly_signals", [
                ("select", "instrument_id," + ANOMALY_COLS), ("instrument_id", _in(sym)),
                ("trade_date", f"gte.{since}"), ("signal_kind", "eq.price"), ("order", "trade_date.desc")])
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403):  # 표 권한이 아직 없음 (GRANT 전). 반복 경고 대신 한 번만 남긴다
                _anomaly_denied = True
                log.info("air.anomaly_signals 읽기 권한 없음 (%s). 이상치 판정은 빈 값으로 둔다", e.response.status_code)
                return []
            raise
    return [{**{k: v for k, v in r.items() if k != "instrument_id"}, "symbol": sym[r["instrument_id"]]} for r in rows]


# ---------- 국내 주요 지표 최신값 (backend 브랜치 macro.py를 옮김, 읽기만) ----------
MACRO_SERIES = [("기준금리", "BOK_BASE_RATE"), ("실업률", "KR_UNEMPLOYMENT_RATE_SA"), ("경제성장률", "KR_GDP_YOY")]
MACRO_SQL = """
select distinct on (series_id) series_id, period_end, value from air.economic_observations
 where series_id = any($1::text[]) order by series_id, period_end desc
"""


def macro_rows(latest: dict[str, dict]) -> list[dict]:
    """[{label, series_id, value, period_end}] 순서는 MACRO_SERIES 기준. 값이 없는 지표는 뺀다."""
    out = []
    for label, sid in MACRO_SERIES:
        r = latest.get(sid)
        if r and r.get("value") is not None:
            pe = r["period_end"]
            out.append({"label": label, "series_id": sid, "value": float(r["value"]),
                        "period_end": _d(pe) if isinstance(pe, str) else pe})
    return out


async def macro(dsn: str) -> list[dict]:
    ids = [sid for _, sid in MACRO_SERIES]
    if dsn:
        rows = await _fetch(dsn, MACRO_SQL, ids)
        return macro_rows({r["series_id"]: r for r in rows})
    latest = {}
    async with _rest_client() as http:
        for sid in ids:
            rows = await _Rest(http).get("economic_observations", [
                ("select", "series_id,period_end,value"), ("series_id", f"eq.{sid}"),
                ("order", "period_end.desc"), ("limit", "1")])
            if rows:
                latest[sid] = rows[0]
    return macro_rows(latest)


# ---------- 원·달러 환율·국고채 최신값 (backend 브랜치에서 옮김, 2026-12-09) ----------
# (음성에 읽을 이름, 계열 ID, 단위): ECOS 일별 시장 지표. 환율은 서울 외환시장 15:30 종가, 금리는 금투협 최종호가수익률.
# 로컬 수집기 air-local/ecos_market 이 평일 09:40·17:40 에 economic_observations 에 올린다
MARKET_RATE_SERIES = [("원·달러 환율", "KR_USDKRW_CLOSE", "KRW"), ("국고채 3년", "KR_KTB_3Y", "%"),
                      ("국고채 10년", "KR_KTB_10Y", "%")]
MARKET_RATE_SQL = """
select series_id, value, period_end from air.economic_observations
 where series_id = $1 order by period_end desc, last_observed_at desc limit 1
"""


async def market_rates(dsn: str) -> list[dict]:
    """[{label, series_id, value, unit, period_end}]. 같은 날 값이 여러 번 올라오면 마지막에 관측된 값. 값이 없는 계열은 뺀다."""
    out = []
    for label, sid, unit in MARKET_RATE_SERIES:
        if dsn:
            rows = await _fetch(dsn, MARKET_RATE_SQL, sid)
        else:
            async with _rest_client() as http:
                rows = await _Rest(http).get("economic_observations", [
                    ("select", "series_id,value,period_end"), ("series_id", f"eq.{sid}"),
                    ("order", "period_end.desc,last_observed_at.desc"), ("limit", "1")])
        if rows and rows[0].get("value") is not None:
            pe = rows[0].get("period_end")
            out.append({"label": label, "series_id": sid, "value": float(rows[0]["value"]), "unit": unit,
                        "period_end": _d(pe) if isinstance(pe, str) else pe})
    return out
