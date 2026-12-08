"""Supabase(AIR) 에서 브리핑 재료를 읽는다. 읽기 전용이다 (briefing_runs 저장만 예외).

연결 문자열은 환경변수 ``AIR_BRIEFING_DATABASE_URL`` 로만 받고 출력하지 않는다.
서비스 롤 권한으로 읽으므로 **모든 사용자별 조회는 user_id 로 먼저 좁힌다.**

마이그레이션 20(브리핑 테이블)이 아직 적용되지 않았어도 돈다.
없는 테이블은 빈 결과를 돌려주고, ``missing_tables`` 에 이름을 남긴다.
컨텍스트에는 "시세 테이블 없음" 으로 들어가서 LLM 이 숫자를 지어내지 않게 한다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Iterable, Protocol

NEW_TABLES = ("instrument_profiles", "market_quotes", "market_flows", "briefing_chunks", "briefing_runs")
# 다른 흐름이 만든 표. 없으면 그 재료만 빠진다 (missing 에는 적지 않고 조용히 빈 값)
OTHER_TABLES = ("economic_observations", "disclosure_reaction_cells", "disclosure_reaction_stocks",
                "disclosure_reaction_recent")


class BriefingRepository(Protocol):
    missing_tables: set[str]

    def holdings(self, user_id: str) -> list[dict]: ...
    def quotes(self, subjects: list[tuple[str, str]], cutoff: datetime, max_age_hours: int) -> list[dict]: ...
    def flows(self, subjects: list[tuple[str, str]], cutoff: datetime) -> list[dict]: ...
    def events_for_instruments(self, instrument_ids: list[str], since: datetime, cutoff: datetime) -> list[dict]: ...
    def market_events(self, since: datetime, cutoff: datetime) -> list[dict]: ...
    def schedule(self, cutoff: datetime, until: datetime) -> list[dict]: ...
    def schedule_impacts(self, event_version_ids: list[str], instrument_ids: list[str]) -> list[dict]: ...
    def anomalies(self, instrument_ids: list[str], since: datetime, cutoff: datetime, scope: str) -> list[dict]: ...
    def daily_rates(self, series_ids: list[str], cutoff: datetime) -> list[dict]: ...
    def disclosure_reactions(self, stock_codes: list[str]) -> dict[str, list[dict]]: ...
    def calendar_importance(self) -> dict[str, dict]: ...
    def search_chunks(self, query_text: str, query_embedding: list[float] | None, instrument_ids: list[str],
                      since: datetime, cutoff: datetime, limit: int, include_market: bool) -> list[dict]: ...


def connect(url_env: str = "AIR_BRIEFING_DATABASE_URL"):
    url = os.environ.get(url_env, "").strip()
    if not url:
        raise SystemExit(f"{url_env} 를 설정하세요 (Supabase AIR 프로젝트 연결 문자열). 값은 출력하지 않는다.")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("psycopg 가 없습니다: pip install -r requirements.txt") from exc
    return psycopg.connect(url, connect_timeout=15, row_factory=dict_row, autocommit=True)


# ---------------------------------------------------------------------------
# SQL — 모두 air 스키마. %(name)s 는 psycopg 파라미터.
# ---------------------------------------------------------------------------

# 보유(최신 스냅샷, 수량>0) ∪ 관심(watchlists) ∪ 앱 설정 관심(user_settings.data.watchlist)
HOLDINGS_SQL = """
with latest_snapshot as (
  select snapshot_id, as_of
  from air.portfolio_snapshots
  where user_id = %(user_id)s
  order by as_of desc
  limit 1
), held as (
  select p.instrument_id, 'held'::text as role, p.quantity, p.market_value, s.as_of as holding_as_of
  from latest_snapshot s
  join air.positions p using (snapshot_id)
  -- 수량을 모르는 보유(수동 등록, quantity null)도 보유로 본다. 수량 0 은 판 것
  where p.instrument_id is not null and (p.quantity is null or p.quantity > 0)
), watched as (
  select wi.instrument_id, 'watch'::text, null::numeric, null::numeric, wi.added_at
  from air.watchlists w
  join air.watchlist_items wi using (watchlist_id)
  where w.user_id = %(user_id)s
), app_watch as (
  select i.instrument_id, 'watch'::text, null::numeric, null::numeric, us.updated_at
  from air.user_settings us
  cross join lateral jsonb_array_elements_text(
      case when jsonb_typeof(us.data->'watchlist') = 'array' then us.data->'watchlist' else '[]'::jsonb end) sym
  join air.instruments i on i.symbol = sym and (i.active_to is null or i.active_to > current_date)
  where us.user_id = %(user_id)s
), unioned as (
  select * from held union all select * from watched union all select * from app_watch
)
select distinct on (u.instrument_id)
  u.instrument_id::text, i.symbol, i.listing_venue, i.currency, i.asset_type,
  i.issuer_entity_id::text,
  {name_expr} as name, {market_expr} as market, {sector_expr} as sector_label, {alias_expr} as aliases,
  u.role, u.quantity, u.market_value, u.holding_as_of
from unioned u
join air.instruments i using (instrument_id)
left join air.entities e on e.entity_id = i.issuer_entity_id
{profile_join}
order by u.instrument_id, case u.role when 'held' then 0 else 1 end
"""

# 대상별·세션별 최신 1행. 마감 시각 이후 행은 보지 않는다.
QUOTES_SQL = """
select distinct on (q.subject_kind, q.subject_code, q.session)
  q.subject_kind, q.subject_code, q.instrument_id::text, q.session, q.as_of, q.price, q.prev_close,
  q.change_pct, q.volume, q.avg_volume_20d, q.unit, q.is_provisional, q.source
from air.market_quotes q
join unnest(%(kinds)s::text[], %(codes)s::text[]) as s(kind, code)
  on q.subject_kind = s.kind and q.subject_code = s.code
where q.as_of <= %(cutoff)s
  and q.as_of >  %(cutoff)s - make_interval(hours => %(max_age)s)
order by q.subject_kind, q.subject_code, q.session, q.as_of desc
"""

# 대상별 가장 최근 거래일의, 투자자별 최신 1행
FLOWS_SQL = """
with latest_day as (
  select f.subject_kind, f.subject_code, max(f.trade_date) as trade_date
  from air.market_flows f
  join unnest(%(kinds)s::text[], %(codes)s::text[]) as s(kind, code)
    on f.subject_kind = s.kind and f.subject_code = s.code
  where f.as_of <= %(cutoff)s and f.as_of > %(cutoff)s - interval '4 days'
  group by 1, 2
)
select distinct on (f.subject_kind, f.subject_code, f.investor)
  f.subject_kind, f.subject_code, f.instrument_id::text, f.trade_date, f.as_of, f.investor,
  f.net_value, f.net_volume, f.unit, f.is_provisional, f.source
from air.market_flows f
join latest_day d using (subject_kind, subject_code, trade_date)
where f.as_of <= %(cutoff)s
order by f.subject_kind, f.subject_code, f.investor, f.as_of desc
"""

# 사건의 "그 시점 최신 판" 만 본다. 정정 공시가 마감 뒤에 나왔으면 정정 전 판을 쓴다.
_LATEST_VERSION = """
  not exists (
    select 1 from air.event_versions v2
    where v2.event_id = v.event_id and v2.revision_no > v.revision_no
      and coalesce(v2.known_from, v2.announced_at) <= %(cutoff)s)
"""

# 사건 시각은 두 개다.
#   발생 시각(occurred) — 공시·발표가 나온 시각. 시간 창(since, cutoff] 은 이것으로 자른다.
#                        분 단위가 없고 날짜만 있으면(time_precision='date') 그날 00:00 KST.
#   인지 시각(known_from) — 우리 DB 가 알게 된 시각. cutoff 이후에 적재된 것은 안 본다.
# known_from 만 쓰면 안 된다: 2022~2026 금리 결정 40건을 2026-12-05 에 백필해서
# known_from 이 전부 12-05 다. 그날 브리핑에 40건이 "새 사건" 으로 쏟아진다.
OCCURRED = "coalesce(v.announced_at, (v.announced_date::timestamp at time zone 'Asia/Seoul'))"
KNOWN_OK = "coalesce(v.known_from, v.announced_at, '-infinity'::timestamptz) <= %(cutoff)s"

_EVENT_COLUMNS = f"""
  v.event_version_id::text, v.event_id::text, v.type_code, t.label_ko, v.stage, v.scope_kind,
  v.title, v.summary, {OCCURRED} as available_at, v.time_precision,
  doc.canonical_url, doc.publisher,
  coalesce((
    select jsonb_agg(jsonb_build_object(
             'metric', f.metric_code, 'role', f.value_role, 'number', f.value_number,
             'text', f.value_text, 'unit', f.unit, 'period', f.period_key)
           order by f.fact_key)
    from air.event_facts f
    where f.event_version_id = v.event_version_id
      and (f.available_at is null or f.available_at <= %(cutoff)s)
  ), '[]'::jsonb) as facts
"""

_EVIDENCE_JOIN = """
left join lateral (
  select d.canonical_url, d.publisher
  from air.event_evidence ev
  join air.source_documents d using (document_id)
  where ev.event_version_id = v.event_version_id
  order by ev.linked_at
  limit 1
) doc on true
"""

EVENTS_FOR_INSTRUMENTS_SQL = f"""
with links as (
  select et.event_version_id, i.instrument_id, 'direct'::text as link,
         null::text as impact_basis, null::numeric as impact_score,
         null::text as estimate_status, null::numeric as relative_reaction
  from air.event_targets et
  join air.instruments i
    on et.instrument_id = i.instrument_id
    or (et.entity_id is not null and et.entity_id = i.issuer_entity_id)
  where i.instrument_id = any(%(ids)s::uuid[])
    and et.review_status <> 'rejected'
  union all
  select eii.event_version_id, eii.instrument_id, 'impact', eii.impact_basis, eii.impact_score,
         p.estimate_status, p.relative_reaction
  from air.event_instrument_impacts eii
  left join air.event_sector_impact_profiles p using (profile_id)
  where eii.instrument_id = any(%(ids)s::uuid[])
    and eii.horizon = '1d'
)
select distinct on (v.event_version_id, l.instrument_id)
  {_EVENT_COLUMNS},
  l.instrument_id::text, l.link, l.impact_basis, l.impact_score, l.estimate_status, l.relative_reaction
from links l
join air.event_versions v using (event_version_id)
join air.event_types t using (type_code)
{_EVIDENCE_JOIN}
where v.stage not in ('scheduled', 'withdrawn')
  and {OCCURRED} >  %(since)s
  and {OCCURRED} <= %(cutoff)s
  and {KNOWN_OK}
  and {_LATEST_VERSION}
order by v.event_version_id, l.instrument_id, case l.link when 'direct' then 0 else 1 end
"""

MARKET_EVENTS_SQL = f"""
select {_EVENT_COLUMNS}
from air.event_versions v
join air.event_types t using (type_code)
{_EVIDENCE_JOIN}
where v.scope_kind in ('market', 'sector')
  and v.stage not in ('scheduled', 'withdrawn')
  and {OCCURRED} >  %(since)s
  and {OCCURRED} <= %(cutoff)s
  and {KNOWN_OK}
  and {_LATEST_VERSION}
order by available_at desc
limit 20
"""

# 예정 일정. 시각이 없고 날짜만 있으면 그날 00:00 KST 로 보고 time_precision 으로 표시를 바꾼다.
SCHEDULE_SQL = f"""
select v.event_version_id::text, e.case_key, v.type_code, t.label_ko, v.title, v.scope_kind, v.time_precision,
       coalesce(v.scheduled_at, (v.scheduled_date::timestamp at time zone 'Asia/Seoul')) as scheduled_at,
       (v.scheduled_at is null) as date_only, v.schedule_source_url
from air.event_versions v
join air.events e on e.event_id = v.event_id
join air.event_types t on t.type_code = v.type_code
where v.stage = 'scheduled'
  and (
    (v.scheduled_at is not null and v.scheduled_at > %(cutoff)s and v.scheduled_at <= %(until)s)
    or (v.scheduled_at is null
        and v.scheduled_date >= (%(cutoff)s at time zone 'Asia/Seoul')::date
        and v.scheduled_date <= (%(until)s at time zone 'Asia/Seoul')::date)
  )
  and coalesce(v.known_from, '-infinity') <= %(cutoff)s
  and {_LATEST_VERSION}
order by scheduled_at
limit 30
"""

# 예정 일정이 내 종목에 얼마나 영향을 줬었나 (사건 중요도 발행분: 업종 반응 프로필)
SCHEDULE_IMPACTS_SQL = """
select eii.event_version_id::text, eii.instrument_id::text, eii.impact_basis, eii.impact_score,
       p.estimate_status, p.relative_reaction
from air.event_instrument_impacts eii
left join air.event_sector_impact_profiles p using (profile_id)
where eii.event_version_id = any(%(evs)s::uuid[])
  and eii.instrument_id = any(%(ids)s::uuid[])
  and eii.horizon = '1d'
  and eii.impact_score is not null
"""

ANOMALIES_SQL = """
select a.signal_id::text, a.instrument_id::text, a.trade_date, a.direction, a.signal_kind,
       a.signal_scope, a.raw_return, a.excess_return, a.index_code, a.z_score, a.judged_at
from air.anomaly_signals a
where a.instrument_id = any(%(ids)s::uuid[])
  and a.signal_scope = %(scope)s
  and a.judged_at >  %(since)s
  and a.judged_at <= %(cutoff)s
order by a.judged_at desc
"""

# ECOS 일별 시장 지표 (환율 종가·국고채). 계열별 최근 2개 관측일. 같은 날 여러 판이면 가장 늦게 본 판.
# 관측일(period_end)이 마감 날짜 이하이고, 우리가 처음 본 시각이 마감 이전인 것만 (미래 누설 방지).
DAILY_RATES_SQL = """
with latest as (
  select distinct on (o.series_id, o.period_end)
         o.series_id, o.period_end, o.value, o.unit, o.first_observed_at
  from air.economic_observations o
  where o.series_id = any(%(ids)s::text[])
    and o.period_end <= (%(cutoff)s at time zone 'Asia/Seoul')::date
    and o.period_end >  (%(cutoff)s at time zone 'Asia/Seoul')::date - 20
    and o.first_observed_at <= %(cutoff)s
  order by o.series_id, o.period_end, o.last_observed_at desc
)
select series_id, period_end, value, unit from (
  select l.*, row_number() over (partition by series_id order by period_end desc) as rn from latest l
) x where rn <= 2
order by series_id, period_end desc
"""

DR_CELLS_SQL = "select type, sector, size, relative, ci_low, ci_high, n from air.disclosure_reaction_cells"
DR_STOCKS_SQL = """
select stock_code, sector, size, as_of from air.disclosure_reaction_stocks where stock_code = any(%(codes)s::text[])
"""
DR_RECENT_SQL = """
select stock_code, type, effective_date, ar1, overlapped, n_total
from air.disclosure_reaction_recent where stock_code = any(%(codes)s::text[])
"""

# family 별 달력 중요도 ★1~3 (calendar-importance-v1, 마이그레이션 23). 반응 측정이 아니라 발표 자체의 우선순위
CALENDAR_SQL = """
select split_part(variant_key, '|', 1) as family, max(calendar_stars) as stars, bool_or(calendar_is_proxy) as proxy
from air.event_sector_impact_profiles where calendar_stars is not null group by 1
"""

CHUNKS_SQL = """
select chunk_id::text, document_id::text, event_version_id::text, source_kind, type_code,
       title, body, canonical_url, available_at, score
from air.match_briefing_chunks(
  %(q)s, %(emb)s::extensions.vector, %(ids)s::uuid[], %(since)s, %(cutoff)s, %(k)s, %(market)s)
"""


def _subjects_params(subjects: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    subjects = list(subjects)
    return {"kinds": [k for k, _ in subjects], "codes": [c for _, c in subjects]}


class SupabaseRepository:
    """psycopg 연결 하나로 읽는다. 연결은 호출자가 닫는다."""

    def __init__(self, conn):
        self.conn = conn
        self.missing_tables = self._detect_missing()

    def _detect_missing(self) -> set[str]:
        rows = self._all(
            "select t from unnest(%(names)s::text[]) t where to_regclass('air.' || t) is null",
            {"names": list(NEW_TABLES) + list(OTHER_TABLES)},
        )
        absent = {r["t"] for r in rows}
        self.absent_other = absent & set(OTHER_TABLES)
        return absent & set(NEW_TABLES)

    def _all(self, sql: str, params: dict[str, Any]) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    # -- 사용자 --------------------------------------------------------------
    def holdings(self, user_id: str) -> list[dict]:
        if "instrument_profiles" in self.missing_tables:
            sql = HOLDINGS_SQL.format(
                name_expr="coalesce(e.name, i.symbol)", market_expr="null::text",
                sector_expr="null::text", alias_expr="'{}'::text[]", profile_join="")
        else:
            sql = HOLDINGS_SQL.format(
                name_expr="coalesce(pr.name_ko, e.name, i.symbol)", market_expr="pr.market",
                sector_expr="pr.sector_label", alias_expr="coalesce(pr.aliases, '{}')",
                profile_join="left join air.instrument_profiles pr on pr.instrument_id = i.instrument_id")
        return self._all(sql, {"user_id": user_id})

    # -- 숫자 ----------------------------------------------------------------
    def quotes(self, subjects, cutoff, max_age_hours):
        if "market_quotes" in self.missing_tables or not subjects:
            return []
        return self._all(QUOTES_SQL, {**_subjects_params(subjects), "cutoff": cutoff, "max_age": max_age_hours})

    def flows(self, subjects, cutoff):
        if "market_flows" in self.missing_tables or not subjects:
            return []
        return self._all(FLOWS_SQL, {**_subjects_params(subjects), "cutoff": cutoff})

    # -- 사건 ----------------------------------------------------------------
    def events_for_instruments(self, instrument_ids, since, cutoff):
        if not instrument_ids:
            return []
        return self._all(EVENTS_FOR_INSTRUMENTS_SQL, {"ids": instrument_ids, "since": since, "cutoff": cutoff})

    def market_events(self, since, cutoff):
        return self._all(MARKET_EVENTS_SQL, {"since": since, "cutoff": cutoff})

    def schedule(self, cutoff, until):
        return self._all(SCHEDULE_SQL, {"cutoff": cutoff, "until": until})

    def schedule_impacts(self, event_version_ids, instrument_ids):
        if not event_version_ids or not instrument_ids:
            return []
        return self._all(SCHEDULE_IMPACTS_SQL, {"evs": event_version_ids, "ids": instrument_ids})

    def anomalies(self, instrument_ids, since, cutoff, scope):
        if not instrument_ids:
            return []
        return self._all(ANOMALIES_SQL, {"ids": instrument_ids, "since": since, "cutoff": cutoff, "scope": scope})

    # -- 다른 흐름이 채운 표 -------------------------------------------------
    def daily_rates(self, series_ids, cutoff):
        if "economic_observations" in self.absent_other or not series_ids:
            return []
        return self._all(DAILY_RATES_SQL, {"ids": series_ids, "cutoff": cutoff})

    def disclosure_reactions(self, stock_codes):
        empty = {"cells": [], "stocks": [], "recent": []}
        if self.absent_other & {"disclosure_reaction_cells", "disclosure_reaction_stocks", "disclosure_reaction_recent"}:
            return empty
        codes = [c for c in stock_codes if c.isdigit()]
        if not codes:
            return empty
        return {"cells": self._all(DR_CELLS_SQL, {}), "stocks": self._all(DR_STOCKS_SQL, {"codes": codes}),
                "recent": self._all(DR_RECENT_SQL, {"codes": codes})}

    def calendar_importance(self):
        rows = self._all(CALENDAR_SQL, {})
        return {r["family"]: {"stars": int(r["stars"]), "proxy": bool(r["proxy"])} for r in rows if r.get("stars")}

    # -- RAG -----------------------------------------------------------------
    def search_chunks(self, query_text, query_embedding, instrument_ids, since, cutoff, limit, include_market):
        if "briefing_chunks" in self.missing_tables:
            return []
        emb = None if query_embedding is None else "[" + ",".join(f"{x:.7f}" for x in query_embedding) + "]"
        return self._all(CHUNKS_SQL, {"q": query_text, "emb": emb, "ids": instrument_ids or [],
                                      "since": since, "cutoff": cutoff, "k": limit, "market": include_market})

    # -- 저장 ----------------------------------------------------------------
    def save_run(self, run: dict) -> str:
        if "briefing_runs" in self.missing_tables:
            raise SystemExit("air.briefing_runs 가 없습니다. db/migrations/20_briefing.sql 을 먼저 적용하세요.")
        sql = """
        insert into air.briefing_runs
          (user_id, slot, briefing_date, cutoff_at, context, context_hash, prompt_version,
           model, output, output_text, verification, status)
        values (%(user_id)s, %(slot)s, %(briefing_date)s, %(cutoff_at)s, %(context)s::jsonb, %(context_hash)s,
                %(prompt_version)s, %(model)s, %(output)s::jsonb, %(output_text)s, %(verification)s::jsonb, %(status)s)
        on conflict (user_id, slot, briefing_date) do update set
          cutoff_at = excluded.cutoff_at, context = excluded.context, context_hash = excluded.context_hash,
          prompt_version = excluded.prompt_version, model = excluded.model, output = excluded.output,
          output_text = excluded.output_text, verification = excluded.verification, status = excluded.status
        where air.briefing_runs.status not in ('sent')
        returning briefing_id::text
        """
        params = dict(run)
        for key in ("context", "output", "verification"):
            params[key] = json.dumps(run.get(key), ensure_ascii=False, default=str) if run.get(key) is not None else None
        rows = self._all(sql, params)
        if not rows:
            raise SystemExit("이미 발송된 브리핑이라 덮어쓰지 않았습니다.")
        return rows[0]["briefing_id"]
