"""팀 AIR 데이터베이스(Supabase Postgres, 스키마 air) 읽기 전용 조회.

데이터 파이프라인(data_analysis 브랜치)이 채우는 표를 음성 답변에 쓴다.
- 예정 일정: air.event_versions (stage='scheduled') + air.events.case_key
- 일정이 종목에 주는 영향: air.event_instrument_impacts → air.event_sector_impact_profiles (업종 반응, 별점)
- 기준금리: air.economic_observations (BOK_BASE_RATE)
- 이상치 판정: air.anomaly_signals (흐름 5가 적재. 2026-12-07 현재 0건)

air 스키마는 RLS로 anon 접근이 막혀 있어 서버 측 DB 연결(AIR_DATABASE_URL)로만 읽는다.
연결은 읽기 전용 트랜잭션으로 연다. 쓰기는 하지 않는다.
"""
from __future__ import annotations

import asyncio
from datetime import date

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

ANOMALY_SQL = """
select i.symbol, a.trade_date, a.direction, a.z_score, a.stock_return, a.excess_return, a.index_code
  from air.anomaly_signals a join air.instruments i on i.instrument_id = a.instrument_id
 where i.symbol = any($1::text[]) and a.trade_date >= $2
 order by a.trade_date desc, abs(a.z_score) desc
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
    rows = await _fetch(dsn, UPCOMING_SQL, start, end, codes)
    return group_events(rows)


async def base_rate(dsn: str) -> dict | None:
    rows = await _fetch(dsn, BASE_RATE_SQL)
    if not rows or rows[0]["now"] is None:
        return None
    r = rows[0]
    return {"rate": float(r["now"]), "asof": r["asof"], "before": _f(r["before"]), "since": r["since"]}


async def anomalies(dsn: str, codes: list[str], since: date) -> list[dict]:
    rows = await _fetch(dsn, ANOMALY_SQL, codes, since)
    return [{**r, "z_score": _f(r["z_score"]), "stock_return": _f(r["stock_return"]),
             "excess_return": _f(r["excess_return"])} for r in rows]
