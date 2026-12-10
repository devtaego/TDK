"""Supabase(air 스키마)에서 시장 정보를 읽는다: 한국 발표 일정, 거시 지표, 업종, 사건 영향. 쓰기는 하지 않는다.

사용자 설정과 전달 기록은 storage.py가 맡는다.
"""
import logging
import re
from datetime import date

import httpx

from ..config import settings

log = logging.getLogger("air.supabase")
# (음성에 읽을 이름, ECOS 계열 ID)
MACRO_SERIES = [("기준금리", "BOK_BASE_RATE"), ("실업률", "KR_UNEMPLOYMENT_RATE_SA"), ("경제성장률", "KR_GDP_YOY")]
# (음성에 읽을 이름, 계열 ID, 단위): ECOS 일별 시장 지표. 환율은 서울 외환시장 15:30 종가, 금리는 금투협 최종호가수익률.
# 로컬 수집기 air-local/ecos_market 이 평일 09:40·17:40 에 economic_observations 에 올린다 (최근 1년). briefing 브랜치와 같은 목록
MARKET_RATE_SERIES = [("원·달러 환율", "KR_USDKRW_CLOSE", "KRW"), ("국고채 3년", "KR_KTB_3Y", "%"),
                      ("국고채 10년", "KR_KTB_10Y", "%")]


# 종목 공시 일정인가
def is_issuer_event(case_key: str | None) -> bool:
    """KIND 공시 본문 속 예정일(유상증자·주총·IR, 마이그레이션 27 disclosure-dates-v1). 한 회사의 일정이라
    그 종목을 가진 사람에게만 말한다."""
    return (case_key or "").startswith("KR:KIND:")


# 일정 키(KR:<기관>:<지표>:...)의 지표 → 발표 family. 정본은 data_analysis flows/02-calendar-sync/schedule_family.py
# INDICATOR_TO_FAMILY. None = 대응 family 없음 (추측하지 않는다)
INDICATOR_TO_FAMILY = {"RATE_MEETING": "RATE", "RATE_DECISION": "RATE", "PPI": "PPI", "CPI": "CPI",
                       "GDP": "GDP", "GNI": "GNI", "BOP": "BOP", "M2": None}


def family_of(case_key: str | None) -> str | None:
    return INDICATOR_TO_FAMILY.get(((case_key or "").split(":") + ["", "", ""])[2])


def _in(values) -> str:
    return "in.(" + ",".join(f'"{v}"' for v in values) + ")"


async def _get(c: httpx.AsyncClient, table: str, params: list[tuple[str, str]]) -> list[dict]:
    r = await c.get("/" + table, params=params)
    r.raise_for_status()
    return r.json()


# Supabase에서 기간 내 예정 발표 일정을 읽음
async def scheduled_rows(start: date, end: date, codes: list[str] | None = None) -> list[dict]:
    """국내 예정 일정 [{date, title, type_code, codes(공시 일정에 걸린 내 종목)}]. briefing 브랜치 supabase.scheduled_events 와 같은 규칙 (2026-12-09):
    - 거시 일정(흐름 2: 금통위·CPI·PPI·국제수지 등)은 모두에게
    - 종목 공시 일정(KR:KIND:…, 452건)은 codes(보유 종목)에 event_targets 로 걸린 것만. codes 가 없으면 넣지 않는다
    - 사건마다 기간 밖 리비전까지 보고 최신 리비전이 아직 scheduled 인 것만. 날짜가 바뀐 공시 일정은 옛 날짜에
      withdrawn 리비전이 올라오므로(마이그레이션 27) 옛 날짜는 빠진다
    - 국내(KR:) 일정만. 미국 일정은 FRED 가 따로 준다"""
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        vers = await _get(c, "event_versions", [
            ("select", "event_version_id,event_id,revision_no,title,type_code,scheduled_date"), ("stage", "eq.scheduled"),
            ("scheduled_date", f"gte.{start}"), ("scheduled_date", f"lte.{end}")])
        if not vers:
            return []
        ev_ids = sorted({v["event_id"] for v in vers})
        latest: dict[str, int] = {}
        for v in await _get(c, "event_versions", [("select", "event_id,revision_no"), ("event_id", _in(ev_ids))]):
            latest[v["event_id"]] = max(latest.get(v["event_id"], 0), v["revision_no"])
        events = {e["event_id"]: e for e in await _get(c, "events", [
            ("select", "event_id,case_key,merged_into_event_id"), ("event_id", _in(ev_ids))])}
        vers = [v for v in vers if v["revision_no"] == latest.get(v["event_id"])
                and (e := events.get(v["event_id"])) and e["merged_into_event_id"] is None
                and (e["case_key"] or "").startswith("KR:")]
        issuer = [v["event_version_id"] for v in vers if is_issuer_event(events[v["event_id"]]["case_key"])]
        mine: dict[str, list[str]] = {}  # event_version_id → 걸린 내 종목코드
        if issuer and codes:
            sym = {i["instrument_id"]: i["symbol"] for i in await _get(c, "instruments", [
                ("select", "instrument_id,symbol"), ("symbol", _in(codes))])}
            if sym:
                for t in await _get(c, "event_targets", [
                        ("select", "event_version_id,instrument_id"), ("event_version_id", _in(issuer)),
                        ("instrument_id", _in(sym)), ("review_status", "neq.rejected")]):
                    got = mine.setdefault(t["event_version_id"], [])
                    if sym[t["instrument_id"]] not in got:
                        got.append(sym[t["instrument_id"]])
    vers = [v for v in vers if not is_issuer_event(events[v["event_id"]]["case_key"]) or v["event_version_id"] in mine]
    # 제목 끝의 날짜("기준금리 결정 (2027-01-14)")는 앞에서 이미 읽으므로 뺀다
    rows = [{"date": date.fromisoformat(v["scheduled_date"]),
             "title": re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)$", "", v["title"]),
             "type_code": v.get("type_code") or "", "codes": mine.get(v["event_version_id"], []),
             "family": family_of(events[v["event_id"]]["case_key"]), "version_id": v["event_version_id"]} for v in vers]
    return sorted(rows, key=lambda r: (r["date"], r["title"]))


# 데이터팀 이상치 판정 (briefing 브랜치에서 가져옴, 2026-12-09)
_NUM_COLS = ("z_score", "raw_return", "stock_return", "excess_return", "index_return", "beta",
             "threshold_on", "baseline_scale")
_anomaly_denied = False  # 표 권한이 없으면 한 번만 남기고 다시 묻지 않는다


async def anomaly_universe() -> set[str]:
    """air.anomaly_universe (마이그레이션 28): 데이터팀 이상치 판정 대상 종목코드 (코스피 보통주 791, 2026-12-09 적재).
    표가 없거나 권한이 없으면 빈 집합 — 그때 앱은 '코스피 + 끝자리 0' 규칙으로 근사한다."""
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        try:
            rows = await _get(c, "anomaly_universe", [("select", "symbol"), ("universe", "eq.kospi_common")])
        except httpx.HTTPStatusError as e:
            log.info("air.anomaly_universe 를 읽지 못함 (%s). 판정 대상은 규칙으로 근사한다", e.response.status_code)
            return set()
    return {r["symbol"] for r in rows}


async def close_judgment(day: date) -> dict | None:
    """air.anomaly_runs · anomaly_holds (마이그레이션 31, 2026-12-10): 그 거래일 흐름 5 종가 판정이 돌았나, 보류한 종목은.
    반환 {"ran": bool, "holds": {종목코드: 이유}}. 표가 없거나 권한이 없으면 None (그때 앱은 예전처럼 '판정 없음 = 이상 없음').
    param_version 이 여럿이면(기준을 바꾼 날) 어느 판이든 돌았으면 돈 것으로 본다."""
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        try:
            runs = await _get(c, "anomaly_runs", [("select", "param_version"), ("signal_scope", "eq.close"),
                                                  ("trade_date", f"eq.{day}")])
            holds = await _get(c, "anomaly_holds", [("select", "symbol,reason"), ("signal_scope", "eq.close"),
                                                    ("trade_date", f"eq.{day}")]) if runs else []
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403, 404):
                log.info("air.anomaly_runs·anomaly_holds 를 읽지 못함 (%s). 마이그레이션 31 전", e.response.status_code)
                return None
            raise
    return {"ran": bool(runs), "holds": {h["symbol"]: h["reason"] for h in holds}}


def anomalies_readable() -> bool:
    """air.anomaly_signals 를 읽을 수 있나 (한 번 401·403 을 받으면 재시작 전까지 False)."""
    return not _anomaly_denied


async def anomalies(codes: list[str], since: date) -> list[dict]:
    """air.anomaly_signals: 흐름 5(signal_scope='close', 종가·시장모형 β)·흐름 6('intraday', 5분봉 v4b) 판정.
    판정은 데이터팀 것이 정본이고, 서버 자체 판정(analysis/anomaly.py)은 팀 판정이 없을 때만 쓴다.
    수익률은 비율(0.0607 = 6.07%). 원인은 판정에 들어 있지 않다."""
    global _anomaly_denied
    if _anomaly_denied or not codes:
        return []
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        sym = {i["instrument_id"]: i["symbol"] for i in await _get(c, "instruments", [
            ("select", "instrument_id,symbol"), ("symbol", _in(codes))])}
        if not sym:
            return []
        try:
            rows = await _get(c, "anomaly_signals", [
                ("select", "signal_id,instrument_id,trade_date,direction,signal_scope,bar_time,time_bucket,z_score,"
                           "raw_return,stock_return,excess_return,index_code,index_return,beta,threshold_on,"
                           "baseline_scale,param_version,judged_at"),
                ("instrument_id", _in(sym)), ("trade_date", f"gte.{since}"), ("signal_kind", "eq.price"),
                ("order", "trade_date.desc")])
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403):  # 표 권한이 아직 없음 (GRANT 전)
                _anomaly_denied = True
                log.info("air.anomaly_signals 읽기 권한 없음 (%s). 이상치 판정은 빈 값으로 둔다", e.response.status_code)
                return []
            raise
    out = []
    for r in rows:
        x = {k: v for k, v in r.items() if k != "instrument_id"}
        x |= {k: None if r.get(k) is None else float(r[k]) for k in _NUM_COLS}
        x["symbol"] = sym[r["instrument_id"]]
        x["trade_date"] = date.fromisoformat(str(r["trade_date"])[:10])
        x["signal_scope"] = r.get("signal_scope") or "close"
        x["bar_time"] = str(r["bar_time"])[:5] if r.get("bar_time") else None
        out.append(x)
    out.sort(key=lambda r: (r["trade_date"], abs(r["z_score"] or 0)), reverse=True)
    return out


# 다가오는 거시 일정 × 내 종목 업종의 과거 반응 (briefing 브랜치에서 가져옴, 2026-12-09)
async def sector_reactions(version_ids: list[str], codes: list[str]) -> dict[str, list[dict]]:
    """{event_version_id: [{code, sector, status, samples, reaction, mean_car_bps}]}.
    근거는 데이터팀 업종 반응 프로필(event_instrument_impacts 1d → event_sector_impact_profiles).
    reaction = 그 발표 다음 거래일 업종이 시장 대비 평소의 몇 배 움직였나. 예측이 아니라 지난 기록이다."""
    if not version_ids or not codes:
        return {}
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        sym = {i["instrument_id"]: i["symbol"] for i in await _get(c, "instruments", [
            ("select", "instrument_id,symbol"), ("symbol", _in(codes))])}
        if not sym:
            return {}
        imps = await _get(c, "event_instrument_impacts", [
            ("select", "event_version_id,instrument_id,profile_id"), ("horizon", "eq.1d"),
            ("event_version_id", _in(version_ids)), ("instrument_id", _in(sym))])
        if not imps:
            return {}
        cls = await _get(c, "instrument_classifications", [
            ("select", "instrument_id,entity_id"), ("scheme", "eq.KRX_SECTOR_INDEX"),
            ("valid_to", "is.null"), ("known_to", "is.null"), ("instrument_id", _in(sym))])
        names = {e["entity_id"]: e["name"] for e in await _get(c, "entities", [
            ("select", "entity_id,name"), ("entity_id", _in({x["entity_id"] for x in cls}))])} if cls else {}
        sector = {x["instrument_id"]: names.get(x["entity_id"]) or "" for x in cls}
        pids = {x["profile_id"] for x in imps if x.get("profile_id")}
        prof = {p["profile_id"]: p for p in await _get(c, "event_sector_impact_profiles", [
            ("select", "profile_id,estimate_status,sample_count,relative_reaction,mean_signed_car_bps"),
            ("profile_id", _in(pids))])} if pids else {}
    out: dict[str, list[dict]] = {}
    for x in imps:
        p = prof.get(x.get("profile_id"), {})
        out.setdefault(x["event_version_id"], []).append({
            "code": sym[x["instrument_id"]], "sector": sector.get(x["instrument_id"], "").split(" (")[0],
            "status": p.get("estimate_status") or "", "samples": p.get("sample_count") or 0,
            "reaction": None if p.get("relative_reaction") is None else float(p["relative_reaction"]),
            "mean_car_bps": None if p.get("mean_signed_car_bps") is None else float(p["mean_signed_car_bps"])})
    return out


# 거시 일정의 달력 중요도 (briefing 브랜치에서 가져옴, 2026-12-09)
async def calendar_stars() -> dict[str, int]:
    """{발표 family: 별 1~3}. calendar-importance-v1 (마이그레이션 23·25, air.event_sector_impact_profiles.calendar_stars).
    반응 측정이 아니라 발표 자체의 정적 우선순위라 업종마다 같으므로 family 마다 한 행만 읽는다."""
    out: dict[str, int] = {}
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        for fam in sorted({f for f in INDICATOR_TO_FAMILY.values() if f}):
            got = await _get(c, "event_sector_impact_profiles", [
                ("select", "calendar_stars"), ("variant_key", f"like.{fam}|*"),
                ("calendar_stars", "not.is.null"), ("limit", "1")])
            if got and got[0].get("calendar_stars"):
                out[fam] = int(got[0]["calendar_stars"])
    return out


async def scheduled_events(start: date, end: date, codes: list[str] | None = None) -> list[tuple[date, str]]:
    """briefing 브랜치와 같은 이름·모양 [(날짜, 음성 제목)]. 규칙은 scheduled_rows."""
    return sorted({(r["date"], r["title"]) for r in await scheduled_rows(start, end, codes)})


# 기준금리·실업률·성장률 최신값
async def latest_macro() -> list[tuple[str, float, date | None]]:
    """[(이름, 값, 기준 시점)]. 기준 시점은 문장에서 'N월 실업률'·'N분기 경제성장률' 로 읽는다 (briefing 판)."""
    out: list[tuple[str, float, date | None]] = []
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        for label, series_id in MACRO_SERIES:
            r = await c.get("/economic_observations_latest", params={
                "select": "value,period_end", "series_id": f"eq.{series_id}", "order": "period_end.desc", "limit": "1"})
            r.raise_for_status()
            rows = r.json()
            if rows and rows[0]["value"] is not None:
                pe = rows[0].get("period_end")
                out.append((label, float(rows[0]["value"]), date.fromisoformat(str(pe)[:10]) if pe else None))
    return out


# 공시 반응 측정 (데이터팀 마이그레이션 22). 표가 없거나 권한이 없으면 빈 값 (호출하는 쪽이 키워드 표로 대신한다)
async def _reaction_rows(table: str, params: list[tuple[str, str]]) -> list[dict]:
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        r = await c.get("/" + table, params=params)
    if r.status_code in (401, 403, 404):
        log.info("air.%s 읽기 불가 (%s)", table, r.status_code)
        return []
    r.raise_for_status()
    return r.json()


async def disclosure_cells() -> list[dict]:
    """공시 유형 × 섹터 × 규모 칸의 평소 대비 반응 배수·95% 구간·표본 수."""
    rows = await _reaction_rows("disclosure_reaction_cells", [("select", "type,sector,size,relative,ci_low,ci_high,n")])
    return [{**r, **{k: None if r.get(k) is None else float(r[k]) for k in ("relative", "ci_low", "ci_high")}} for r in rows]


async def disclosure_profiles(codes: list[str]) -> list[dict]:
    """종목의 최근 섹터·규모 (칸을 고르는 데 쓴다)."""
    codes = [c for c in codes if c.isdigit()]
    if not codes:
        return []
    return await _reaction_rows("disclosure_reaction_stocks", [("select", "stock_code,sector,size,as_of"), ("stock_code", _in(codes))])


# 같은 종목·같은 유형 공시의 과거 반응 (데이터팀 disclosure-precedent-v1, briefing 브랜치에서 가져옴)
async def disclosure_history(code: str, typ: str, before: date) -> tuple[list[dict], int]:
    """반영일이 before 보다 앞선 최근 사건(최근 것부터, 최대 3건)과 그 전체 건수.
    표에는 최근 3건과 전체 건수(n_total)만 있다. before 이후 사건은 건수에서도 뺀다."""
    rows = await _reaction_rows("disclosure_reaction_recent", [
        ("select", "effective_date,ar1,overlapped,n_total"), ("stock_code", f"eq.{code}"), ("type", f"eq.{typ}"),
        ("order", "effective_date.desc")])
    rows = [{**r, "ar1": None if r.get("ar1") is None else float(r["ar1"]),
             "effective_date": date.fromisoformat(str(r["effective_date"])[:10])} for r in rows]
    if not rows:
        return [], 0
    keep = [r for r in rows if r["effective_date"] < before]
    return keep, int(rows[0]["n_total"]) - (len(rows) - len(keep))


# 원·달러 환율·국고채 3년·10년 최신값 (거래일 종가)
async def latest_market_rates() -> list[tuple[str, float, str]]:
    """[(이름, 값, 단위)]. 같은 날 값이 여러 번 올라오면 마지막에 관측된 값을 쓴다. 값이 없는 계열은 뺀다."""
    out: list[tuple[str, float, str]] = []
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        for label, series_id, unit in MARKET_RATE_SERIES:
            r = await c.get("/economic_observations", params={
                "select": "value,period_end", "series_id": f"eq.{series_id}",
                "order": "period_end.desc,last_observed_at.desc", "limit": "1"})
            r.raise_for_status()
            rows = r.json()
            if rows and rows[0]["value"] is not None:
                out.append((label, float(rows[0]["value"]), unit))
    return out


# 테이블 한 번 읽기
async def _rows(c: httpx.AsyncClient, table: str, **params) -> list[dict]:
    r = await c.get("/" + table, params=params)
    r.raise_for_status()
    return r.json()


# 종목의 업종 이름 (없으면 None)
async def sector_name(code: str) -> str | None:
    if not settings.supabase_enabled:
        return None
    try:
        async with httpx.AsyncClient(**settings.supabase_http) as c:
            ins = await _rows(c, "instruments", select="instrument_id", symbol=f"eq.{code}")
            cls = ins and await _rows(c, "instrument_classifications", select="entity_id", entity_kind="eq.sector",
                                      valid_to="is.null", instrument_id=f"eq.{ins[0]['instrument_id']}")
            ent = cls and await _rows(c, "entities", select="name", entity_id=f"eq.{cls[0]['entity_id']}")
            return ent[0]["name"] if ent else None
    except Exception as e:  # 업종을 못 가져와도 이상 변동 알림은 나가야 한다
        log.warning("%s 업종 조회 실패: %s", code, e)
        return None


# 종목별 사건 영향 별점 최근 10건
async def impacts_for(code: str) -> list[dict]:
    """별점은 업종·유형 단위 사전 분포에서 나온 값이라 종목 고유의 변동성 예측이 아니다."""
    if not settings.supabase_enabled:
        return []
    try:
        async with httpx.AsyncClient(**settings.supabase_http) as c:
            ins = await _rows(c, "instruments", select="instrument_id", symbol=f"eq.{code}")
            return ins and await _rows(  # 미국 티커 등 Supabase 종목표에 없는 종목은 빈 목록
                c, "event_instrument_impacts", select="type_code,horizon,impact_score,rationale,computed_at",
                instrument_id=f"eq.{ins[0]['instrument_id']}", order="computed_at.desc", limit="10")
    except Exception as e:  # 영향 별점을 못 가져와도 화면은 떠야 한다
        log.warning("%s 영향 별점 조회 실패: %s", code, e)
        return []
