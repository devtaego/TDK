"""팀 AIR 데이터베이스(Supabase Postgres, 스키마 air) 읽기 전용 조회.

데이터 파이프라인(data_analysis 브랜치)이 채우는 표를 음성 답변에 쓴다.
- 예정 일정: air.event_versions (stage='scheduled') + air.events.case_key
- 일정이 종목에 주는 영향: air.event_instrument_impacts → air.event_sector_impact_profiles (업종 반응 배율, 달력 중요도)
- 공시 반응: air.disclosure_reaction_cells·_stocks·_recent (데이터팀 공시 반응 측정 v1)
- 기준금리: air.economic_observations (BOK_BASE_RATE)
- 환율·국고채 일별: air.economic_observations (KR_USDKRW_CLOSE·KR_KTB_3Y·KR_KTB_10Y, pipeline/ecos_market)
- 이상치 판정: air.anomaly_signals — 흐름 5(signal_scope='close', 시장모형 β, 마이그레이션 18)와
  흐름 6(signal_scope='intraday', 5분봉 v4b, 마이그레이션 21)이 같은 표에 쓴다. 판정은 데이터팀 것이 정본이고,
  이 서버의 자체 판정(analysis/anomaly.py)은 팀 판정이 없을 때만 쓴다

air 스키마는 RLS로 anon 접근이 막혀 있어 서버 측 자격으로만 읽는다.
SUPABASE_URL + SUPABASE_KEY(서버용 secret 키)로 PostgREST GET 만 부른다 — 쓰기는 하지 않는다.
2026-12-08 에 Postgres 연결 문자열(AIR_DATABASE_URL) 경로를 걷어내고 backend 브랜치의
app/clients/supabase.py 와 같은 방식(settings.supabase_http)으로 맞췄다. 그때 함께 빠진 것은
근거 글 검색(air.match_briefing_chunks)뿐이다 — PostgREST 는 GET 만 쓰기로 해서 함수를 부를 수 없고,
그 하나를 쓰던 구조화 브리핑(app/structured)도 같이 지웠다.
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

import httpx

from ..config import settings
from ..schemas import IndexQuote

log = logging.getLogger("air.supabase")

# 일정 키(KR:<기관>:<지표>:...)의 3번째 칸 → 음성에 읽을 이름. 정본은 flows/02-calendar-sync/schedule_family.py
INDICATOR_NAME = {
    "RATE_DECISION": "한국은행 기준금리 결정", "RATE_MEETING": "한국은행 기준금리 결정",
    "CPI": "소비자물가 발표", "PPI": "생산자물가 발표", "GDP": "국내총생산 발표",
    "GNI": "국민소득 발표", "BOP": "국제수지 발표", "M2": "통화량 발표",
}

# 일정 키의 지표 → 발표 family. 정본은 data_analysis flows/02-calendar-sync/schedule_family.py INDICATOR_TO_FAMILY.
# None = 대응 family 없음 (추측하지 않는다)
INDICATOR_TO_FAMILY = {"RATE_MEETING": "RATE", "RATE_DECISION": "RATE", "PPI": "PPI", "CPI": "CPI",
                       "GDP": "GDP", "GNI": "GNI", "BOP": "BOP", "M2": None}
# family 별 달력 중요도 (calendar-importance-v1, 마이그레이션 23 의 event_sector_impact_profiles.calendar_stars).
# 반응 측정이 아니라 발표 자체의 정적 우선순위라 업종마다 같다


def _f(v):
    return None if v is None else float(v)


def is_issuer_event(case_key: str | None) -> bool:
    """KIND 공시 본문 속 예정일(disclosure-dates-v1). 한 회사의 일정이라 보유 종목에만 말한다."""
    return (case_key or "").startswith("KR:KIND:")


def group_events(rows: list[dict]) -> list[dict]:
    """조회 행(일정 × 종목)을 일정 단위로 묶는다."""
    out: dict[str, dict] = {}
    for r in rows:
        ind = (r["case_key"].split(":") + ["", "", ""])[2]
        # 제목 끝의 날짜("… (2027-01-14)")는 음성이 앞에서 날짜를 읽으므로 뺀다
        title = INDICATOR_NAME.get(ind) or re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)$", "", r["title"])
        ev = out.setdefault(r["case_key"], {
            "date": r["d"], "case_key": r["case_key"], "indicator": ind,
            "title": title, "official_title": r["title"],
            "type_code": r["type_code"], "impacts": [],
            # 종목 공시 일정(KR:KIND:…)이 걸린 내 종목 코드. 거시 일정은 빈 목록
            "targets": list(r.get("targets") or []),
        })
        if r.get("symbol"):
            ev["impacts"].append({
                "code": r["symbol"], "sector": (r.get("sector") or "").split(" (")[0],
                "status": r.get("estimate_status") or "",
                "samples": r.get("sample_count") or 0, "reaction": _f(r.get("relative_reaction")),
                "mean_car_bps": _f(r.get("mean_signed_car_bps")),
            })
    return list(out.values())


async def calendar_importance() -> dict[str, dict]:
    """{family: {"stars": 1~3, "proxy": 다른 지표에서 빌려 온 값인가}}"""
    rows = []
    async with _rest_client() as http:
            db = _Rest(http)
            for fam in sorted({f for f in INDICATOR_TO_FAMILY.values() if f}):
                got = await db.get("event_sector_impact_profiles", [
                    ("select", "calendar_stars,calendar_is_proxy"), ("variant_key", f"like.{fam}|*"),
                    ("calendar_stars", "not.is.null"), ("limit", "1")])
                if got:
                    rows.append({"family": fam, "stars": got[0]["calendar_stars"], "proxy": got[0]["calendar_is_proxy"]})
    return {r["family"]: {"stars": int(r["stars"]), "proxy": bool(r["proxy"])} for r in rows if r.get("stars")}


def attach_calendar(events: list[dict], cal: dict[str, dict]) -> list[dict]:
    for ev in events:
        fam = INDICATOR_TO_FAMILY.get(ev.get("indicator"))
        c = cal.get(fam) if fam else None
        ev["family"] = fam
        ev["calendar_stars"] = c["stars"] if c else None
        ev["calendar_is_proxy"] = c["proxy"] if c else None
    return events


async def upcoming_events(codes: list[str], start: date, end: date) -> list[dict]:
    rows = await _rest_upcoming_rows(codes, start, end)
    try:
        cal = await calendar_importance()
    except Exception as e:  # 달력 중요도가 없어도 일정은 말한다
        log.info("달력 중요도 조회 실패: %s", e)
        cal = {}
    return attach_calendar(group_events(rows), cal)


async def base_rate() -> dict | None:
    rows = [await _rest_base_rate_row()]
    if not rows or rows[0]["now"] is None:
        return None
    r = rows[0]
    return {"rate": float(r["now"]), "asof": r["asof"], "before": _f(r["before"]), "since": r["since"]}


_NUM_COLS = ("z_score", "raw_return", "stock_return", "excess_return", "index_return", "beta",
             "threshold_on", "baseline_scale")


def _anomaly_row(r: dict) -> dict:
    out = {**r, **{k: _f(r.get(k)) for k in _NUM_COLS}}
    out["signal_scope"] = r.get("signal_scope") or "close"
    bt = r.get("bar_time")
    out["bar_time"] = bt.strftime("%H:%M") if hasattr(bt, "strftime") else (str(bt)[:5] if bt else None)
    return out


async def anomalies(codes: list[str], since: date) -> list[dict]:
    """흐름 5·6 판정. 장중(intraday)과 종가(close)가 섞여 온다 — signal_scope 로 구분한다."""
    rows = await _rest_anomaly_rows(codes, since)
    return [_anomaly_row(r) for r in rows]


# ----- Supabase REST (PostgREST) 읽기 -----

class _Rest:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http

    async def get(self, table: str, params: list[tuple[str, str]]) -> list[dict]:
        r = await self.http.get("/" + table, params=params)
        r.raise_for_status()
        return r.json()


def _rest_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(**settings.supabase_http)


def _in(values) -> str:
    return "in.(" + ",".join(f'"{v}"' for v in values) + ")"


def _d(v) -> date | None:
    return date.fromisoformat(v[:10]) if v else None


async def _my_scheduled(db: _Rest, codes: list[str], start: date, end: date):
    """기간 안의 국내 예정 일정 중 이 사용자에게 말할 것: 사건마다 최신 리비전이 아직 scheduled 인 것.
    종목 공시 일정(KR:KIND:…)은 전 종목 것이 들어 있으므로 event_targets 로 내 종목에 걸린 것만 남긴다.
    → (버전 행들, {event_id: events 행}, {instrument_id: 종목코드}, {event_version_id: [내 종목코드]})"""
    vers = await db.get("event_versions", [
        ("select", "event_version_id,event_id,revision_no,title,type_code,scheduled_date,announced_date"),
        ("stage", "eq.scheduled"), ("scheduled_date", f"gte.{start}"), ("scheduled_date", f"lte.{end}")])
    if not vers:
        return [], {}, {}, {}
    ev_ids = sorted({v["event_id"] for v in vers})
    # 사건마다 가장 최근 버전만 (기간 밖 버전까지 포함해 비교). 날짜가 바뀐 공시 일정은 옛 날짜에 withdrawn
    # 리비전이 올라오므로(마이그레이션 27) 옛 날짜의 scheduled 는 여기서 빠진다
    latest: dict[str, int] = {}
    for v in await db.get("event_versions", [("select", "event_id,revision_no"), ("event_id", _in(ev_ids))]):
        latest[v["event_id"]] = max(latest.get(v["event_id"], 0), v["revision_no"])
    events = {e["event_id"]: e for e in await db.get("events", [
        ("select", "event_id,case_key,merged_into_event_id"), ("event_id", _in(ev_ids))])}
    vers = [v for v in vers if v["revision_no"] == latest.get(v["event_id"])
            and (e := events.get(v["event_id"])) and e["merged_into_event_id"] is None
            and (e["case_key"] or "").startswith("KR:")]
    if not vers:
        return [], events, {}, {}

    sym, targets = {}, {}
    if codes:
        sym = {i["instrument_id"]: i["symbol"] for i in await db.get("instruments", [
            ("select", "instrument_id,symbol"), ("symbol", _in(codes))])}
    kind_ids = [v["event_version_id"] for v in vers if is_issuer_event(events[v["event_id"]]["case_key"])]
    if kind_ids and sym:
        for t in await db.get("event_targets", [
                ("select", "event_version_id,instrument_id"), ("event_version_id", _in(kind_ids)),
                ("instrument_id", _in(sym)), ("review_status", "neq.rejected")]):
            got = targets.setdefault(t["event_version_id"], [])
            if sym[t["instrument_id"]] not in got:
                got.append(sym[t["instrument_id"]])
    vers = [v for v in vers if not is_issuer_event(events[v["event_id"]]["case_key"])
            or v["event_version_id"] in targets]
    return vers, events, sym, targets


async def scheduled_events(start: date, end: date, codes: list[str] | None = None) -> list[tuple[date, str]]:
    """backend 브랜치 scheduled_events 와 같은 이름·반환 모양 [(날짜, 음성 제목)]. 2026-12-09 briefing 으로 가져와 고침:
    - 국내(KR:) 일정만 (미국 일정은 FRED 가 따로 준다)
    - 사건별 최신 리비전은 기간 밖 리비전까지 보고 고른다 (backend 는 기간 안에서만 골랐다)
    - 종목 공시 일정(KR:KIND:… 유상증자·주총·IR 452건)은 codes(내 보유 종목)에 걸린 것만.
      codes 를 안 주면 공시 일정은 하나도 넣지 않는다 (backend 는 전 종목 것을 모두에게 돌려줬다)"""
    async with _rest_client() as http:
        vers, _, _, _ = await _my_scheduled(_Rest(http), codes or [], start, end)
    out = [(_d(v["scheduled_date"]), re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)$", "", v["title"])) for v in vers]
    return sorted(set(out))


async def _rest_upcoming_rows(codes: list[str], start: date, end: date) -> list[dict]:
    async with _rest_client() as http:
        db = _Rest(http)
        vers, events, sym, targets = await _my_scheduled(db, codes, start, end)
        if not vers:
            return []
        impacts, sector, prof = {}, {}, {}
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
                "title": v["title"], "type_code": v["type_code"], "targets": targets.get(v["event_version_id"], [])}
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
                ("select", "signal_id,instrument_id,trade_date,direction,signal_scope,bar_time,time_bucket,z_score,"
                           "raw_return,stock_return,excess_return,index_code,index_return,beta,threshold_on,"
                           "baseline_scale,param_version,judged_at"),
                ("instrument_id", _in(sym)), ("trade_date", f"gte.{since}"), ("signal_kind", "eq.price"),
                ("order", "trade_date.desc")])
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403):  # 표 권한이 아직 없음 (GRANT 전). 반복 경고 대신 한 번만 남긴다
                _anomaly_denied = True
                log.info("air.anomaly_signals 읽기 권한 없음 (%s). 이상치 판정은 빈 값으로 둔다", e.response.status_code)
                return []
            raise
    out = [{**{k: v for k, v in r.items() if k != "instrument_id"}, "symbol": sym[r["instrument_id"]],
            "trade_date": _d(r["trade_date"])} for r in rows]
    out.sort(key=lambda r: (r["trade_date"], abs(r["z_score"] or 0)), reverse=True)
    return out


# ---------- 국내 주요 지표 최신값 (backend 브랜치 macro.py를 옮김, 읽기만) ----------
MACRO_SERIES = [("기준금리", "BOK_BASE_RATE"), ("실업률", "KR_UNEMPLOYMENT_RATE_SA"), ("경제성장률", "KR_GDP_YOY")]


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


async def macro() -> list[dict]:
    ids = [sid for _, sid in MACRO_SERIES]
    latest = {}
    async with _rest_client() as http:
        for sid in ids:
            rows = await _Rest(http).get("economic_observations", [
                ("select", "series_id,period_end,value"), ("series_id", f"eq.{sid}"),
                ("order", "period_end.desc"), ("limit", "1")])
            if rows:
                latest[sid] = rows[0]
    return macro_rows(latest)


# ---------- 환율·국고채 일별 (ECOS, pipeline/ecos_market 이 economic_observations 에 올린다) ----------
# (음성에 읽을 이름, series_id, 단위). 환율은 서울 외환시장 15:30 종가, 금리는 금투협 최종호가수익률
MARKET_RATE_SERIES = [("원·달러 환율", "KR_USDKRW_CLOSE", "KRW"), ("국고채 3년", "KR_KTB_3Y", "%"),
                      ("국고채 10년", "KR_KTB_10Y", "%")]


def market_rate_quotes(rows: list[dict]) -> list[tuple[str, str, IndexQuote]]:
    """계열마다 최신 두 날(같은 날 여러 판이면 마지막에 본 판)로 값·전일 대비를 만든다. 두 날이 없으면 뺀다."""
    by: dict[str, list[tuple[date, float]]] = {}
    for r in rows:
        pe = r["period_end"]
        d = _d(pe) if isinstance(pe, str) else pe
        seq = by.setdefault(r["series_id"], [])
        if not seq or seq[-1][0] != d:  # 정렬: 날짜 내림차순, 같은 날은 최근 판 먼저
            seq.append((d, float(r["value"])))
    out = []
    for name, sid, unit in MARKET_RATE_SERIES:
        seq = sorted(by.get(sid, []), reverse=True)
        if len(seq) < 2:
            continue
        (d, v), (_, prev) = seq[0], seq[1]
        out.append((name, unit, IndexQuote(name=name, value=v, change_rate=(v / prev - 1) * 100 if prev else 0.0,
                                           as_of=d.isoformat(), prev=prev)))
    return out


async def market_rates(today: date | None = None) -> list[tuple[str, str, IndexQuote]]:
    since = (today or date.today()) - timedelta(days=21)
    ids = [sid for _, sid, _ in MARKET_RATE_SERIES]
    async with _rest_client() as http:
        rows = await _Rest(http).get("economic_observations", [
            ("select", "series_id,period_end,value,last_observed_at"), ("series_id", f"in.({','.join(ids)})"),
            ("period_end", f"gte.{since.isoformat()}"), ("order", "period_end.desc,last_observed_at.desc")])
    return market_rate_quotes(rows)


# ---------- 공시 반응 측정 (마이그레이션 22: 앱이 쓰는 값만, analysis/disclosure_reaction.py) ----------
_dr_denied = False


async def _dr_rest(table: str, params: list[tuple[str, str]]) -> list[dict]:
    """공시 반응 표 REST 조회. 표가 없거나(마이그레이션 22 전) 권한이 없으면 빈 값을 한 번만 알린다."""
    global _dr_denied
    if _dr_denied:
        return []
    async with _rest_client() as http:
        r = await http.get("/" + table, params=params)
        if r.status_code in (401, 403, 404):
            _dr_denied = True
            log.info("air.%s 읽기 불가 (%s). 공시 중요도는 키워드 표로 대신한다", table, r.status_code)
            return []
        r.raise_for_status()
        return r.json()


async def disclosure_cells() -> list[dict]:
    rows = await _dr_rest(
        "disclosure_reaction_cells", [("select", "type,sector,size,relative,ci_low,ci_high,n")])
    return [{**r, **{k: _f(r.get(k)) for k in ("relative", "ci_low", "ci_high")}} for r in rows]


async def disclosure_profiles(codes: list[str]) -> list[dict]:
    codes = [c for c in codes if c.isdigit()]
    if not codes:
        return []
    return await _dr_rest("disclosure_reaction_stocks", [("select", "stock_code,sector,size,as_of"), ("stock_code", _in(codes))])


async def disclosure_history(code: str, typ: str, before: date) -> tuple[list[dict], int]:
    """같은 종목·같은 유형의 최근 사건 중 반영일이 before 보다 앞선 것(최근 것부터, 최대 3건)과 그 전체 건수.
    표에는 최근 3건과 전체 건수(n_total)만 있다. before 이후 사건은 건수에서도 뺀다."""
    rows = await _dr_rest("disclosure_reaction_recent", [
            ("select", "effective_date,ar1,overlapped,n_total"), ("stock_code", f"eq.{code}"), ("type", f"eq.{typ}"),
            ("order", "effective_date.desc")])
    rows = [{**r, "ar1": _f(r["ar1"]),
             "effective_date": r["effective_date"] if isinstance(r["effective_date"], date) else _d(r["effective_date"])}
            for r in rows]
    if not rows:
        return [], 0
    keep = [r for r in rows if r["effective_date"] < before]
    return keep, int(rows[0]["n_total"]) - (len(rows) - len(keep))
