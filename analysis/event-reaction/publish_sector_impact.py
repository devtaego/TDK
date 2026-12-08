"""업종 반응을 운영 DB 의 업종 중요도 테이블에 발행한다 (종목 영향 사슬의 입력). 별점은 매기지 않는다.

    index_reaction_profiles (적재된 반응 분석)
        → event_sector_impact_profiles  반응 배율·표본·상태 + 달력 별점(따로 싣는다)   model_version='reaction-profile-v1'
        → event_instrument_impacts      이미 계산된 사건 전부를 새 발행 기준으로 갱신 (instrument_impact.sql 을 그대로 실행)

2026-12-08 결정 (마이그레이션 23): 반응성으로 별점을 매기지 않는다.
    전에는 실증 별점(stars-v1)을 index_reaction_profiles.stars 에 쓰고, 달력 별점과 평균해 importance_score 에 넣었다
    (combined-stars-v1). 이제 importance_score 는 비우고(NULL), 반응 크기는 relative_reaction(배율)으로만 싣는다.
    달력 별점은 반응이 아니라 발표 자체의 정적 우선순위라 calendar_stars·calendar_is_proxy 열에 따로 둔다.
    예전 규칙은 _retired/ (publish_importance.py, combine_importance.py) 에 남겨 두었다.

순서: prepare_storage → verify_storage → load_storage → complete_storage → **publish_sector_impact**

계산은 전부 운영 DB 안에서 SQL 한 번으로 한다. 재료(프로필·지수·업종 엔티티)가 이미 DB 에 있다.
    측정 쓸 수 있음   보류 상태가 아니고, 표본 >= MIN_EVENTS, 배율·|CAR| 중앙값이 있다
    상태             측정 쓸 수 있음 → ready / 아니고 달력 별점(대용 아님)이 있음 → research_prior / 그 밖 → low_sample
    달력 별점        $AIR_EVIDENCE_ROOT/importance/mapping.json 의 families (importance_stars, importance_is_proxy)
    type_code       family_type_map.json (매핑에 없는 family 는 발행하지 않는다)

발행 대상
    원본 실행   가장 최근에 분석된 `sector_market_adjusted` 실행 (또는 --source-run-id)
    새 실행     model_version='reaction-profile-v1', model_run_id 는 원본 실행에서 정해진다 (다시 돌려도 같은 값, 중복 없음)
    시장지수(001·101)는 발행하지 않는다 (sector_kind 가 'sector' 고정)

    python publish_sector_impact.py --sql-only --source-run-id <uuid>   # SQL 만 만든다 (out/publish_sector_impact.sql)
    python publish_sector_impact.py --dry-run                           # 운영 DB 에서 실행 후 되돌린다 (결과 숫자만 본다)
    python publish_sector_impact.py                                     # 발행 + 검증
연결: 환경변수 AIR_REACTION_DATABASE_URL (load_storage.py 와 같다. 출력하지 않는다)
전제: 마이그레이션 23 적용 (calendar_stars 열, ready 조건에서 importance_score 제외, 종목 영향 점수 없이 프로필 연결)
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import uuid

from analyze_daily import HERE, KST, write_json
from family_map import load_map

PUBLISH_RULE = "reaction-profile-v1"
CALENDAR_RULE = "calendar-importance-v1"
SECTOR_NAMESPACE = "KRX_SECTOR_INDEX"
MIN_EVENTS = 10             # 이보다 적으면 측정을 쓰지 않는다 (예전 stars-v1 의 보류 기준과 같다)
HOLD_STATUSES = {"insufficient_controls", "insufficient_events", "withheld", "held", "pending"}
IMPACT_SQL = HERE.parent.parent / "db" / "queries" / "instrument_impact.sql"
IMPACT_RULE = "sector-profile-v1"
IMPACT_TARGET_LINE = "   where ev.event_version_id = :event_version_id"
IMPACT_REFRESH_TARGET = ("   where ev.event_version_id in (select distinct event_version_id from air.event_instrument_impacts"
                         f" where rule_version = '{IMPACT_RULE}')")


def lit(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def load_rules():
    root = os.environ.get("AIR_EVIDENCE_ROOT")
    if not root:
        raise SystemExit("AIR_EVIDENCE_ROOT 를 설정하세요 (analysis-data/evidence). 달력 별점 mapping.json 을 읽는다.")
    mapping = json.loads((Path(os.path.expanduser(root)) / "importance" / "mapping.json").read_text(encoding="utf-8-sig"))
    families = mapping["families"]
    type_map = load_map()["family_to_type_code"]
    rows = []
    for family, type_code in sorted(type_map.items()):
        if family not in families:
            raise SystemExit(f"달력 별점이 없는 family: {family}. apply_calendar_importance.py 를 먼저 돌리세요.")
        f = families[family]
        rows.append((family, f["importance_stars"], bool(f["importance_is_proxy"]), type_code))
    horizons = {int(k): v for k, v in load_map()["horizon"].items() if not k.startswith("_")}
    return rows, horizons, mapping.get("rule_version", CALENDAR_RULE)


def usable_case(p="p") -> str:
    """측정을 쓸 수 있나 (SQL boolean). 별점을 매기지 않고, 쓸 수 있는지만 본다."""
    holds = ",".join(lit(x) for x in sorted(HOLD_STATUSES))
    return (f"(lower(coalesce({p}.estimate_status,'')) not in ({holds}) "
            f"and coalesce({p}.sample_count, 0) >= {MIN_EVENTS} "
            f"and {p}.reaction_multiple is not null and {p}.median_abs_car is not null)")


def calc_cte(source_run: str, rules, horizons) -> str:
    """원본 실행의 프로필 → 업종 중요도 행. 점수(importance_score)는 비운다."""
    cal = ",\n  ".join(f"({lit(f)},{s if s is not None else 'null'},{lit(x)},{lit(t)})" for f, s, x, t in rules)
    hz = " ".join(f"when {k} then {lit(v)}" for k, v in sorted(horizons.items()))
    return f"""cal(family, cal_stars, is_proxy, type_code) as (values
  {cal}),
emp as (
  select p.*, {usable_case('p')} as usable from air.index_reaction_profiles p
   where p.model_run_id = {lit(source_run)}::uuid and p.split = 'pooled'
     and p.horizon_days in ({",".join(str(k) for k in sorted(horizons))})),
calc as (
  select c.type_code, en.entity_id as sector_id, emp.family || '|' || emp.cohort as variant_key,
         'sector_index'::text as reaction_scope,
         case emp.horizon_days {hz} end as horizon, i.market_index_code as benchmark_code,
         emp.sample_count,
         round((emp.median_abs_car * 10000)::numeric, 2) as median_abs_car_bps,
         round((emp.median_signed_car * 10000)::numeric, 2) as mean_signed_car_bps,
         round(emp.reaction_multiple::numeric, 6) as relative_reaction,
         null::numeric as importance_score,
         c.cal_stars::smallint as calendar_stars, c.is_proxy as calendar_is_proxy,
         case when emp.usable then 'ready'
              when not c.is_proxy and c.cal_stars is not null then 'research_prior'
              else 'low_sample' end as estimate_status
    from emp join cal c using (family)
    join air.index_reaction_indices i on i.index_code = emp.index_code
    join air.entities en on en.namespace = {lit(SECTOR_NAMESPACE)} and en.entity_kind = 'sector'
                        and en.canonical_code = emp.index_code)"""


def build_publish_sql(source_run, published_run, run_row, rules, horizons) -> str:
    return f"""-- 업종 반응 발행 {PUBLISH_RULE} (publish_sector_impact.py 가 만든다. 손으로 고치지 않는다). 별점 없음
-- 원본 실행 {source_run} → 발행 실행 {published_run}
begin;

-- 1) 발행 실행
insert into air.impact_model_runs (model_run_id, model_version, dataset_version, trained_from, trained_through,
                                   method, artifact_ref, published_at)
select {lit(published_run)}::uuid, {lit(PUBLISH_RULE)}, {lit(run_row['dataset_version'])},
       m.trained_from, m.trained_through, {lit(json.dumps(run_row['method'], ensure_ascii=False))}::jsonb,
       'analysis/event-reaction/publish_sector_impact.py', now()
  from air.impact_model_runs m where m.model_run_id = {lit(source_run)}::uuid
on conflict do nothing;

-- 2) 업종 중요도 (importance_score 는 비운다)
insert into air.event_sector_impact_profiles (model_run_id, type_code, sector_id, variant_key, reaction_scope, horizon,
       benchmark_code, sample_count, median_abs_car_bps, mean_signed_car_bps, relative_reaction, importance_score,
       calendar_stars, calendar_is_proxy, estimate_status)
with {calc_cte(source_run, rules, horizons)}
select {lit(published_run)}::uuid, type_code, sector_id, variant_key, reaction_scope, horizon, benchmark_code, sample_count,
       median_abs_car_bps, mean_signed_car_bps, relative_reaction, importance_score, calendar_stars, calendar_is_proxy,
       estimate_status
  from calc
on conflict (model_run_id, type_code, sector_id, variant_key, reaction_scope, horizon, benchmark_code) do nothing;

-- 3) 이미 계산된 사건의 종목 영향 갱신 (db/queries/instrument_impact.sql)
{refresh_impacts_sql()};
"""


def refresh_impacts_sql() -> str:
    """db/queries/instrument_impact.sql 을 이미 계산된 사건 전부에 대해 돌리는 문장.

    질의 본문은 그 파일 하나에만 있다. 대상 줄 한 줄만 바꾼다. 줄이 바뀌었으면 멈춘다.
    """
    text = IMPACT_SQL.read_text(encoding="utf-8")
    body = text.split("\n-- 확인")[0]
    if body.count(IMPACT_TARGET_LINE) != 1 or "do update" not in body:
        raise SystemExit(f"{IMPACT_SQL} 의 대상 줄 또는 갱신(on conflict do update) 구문을 찾지 못했다. 스크립트를 함께 고치세요.")
    return body.replace(IMPACT_TARGET_LINE, IMPACT_REFRESH_TARGET).rstrip().rstrip(";")


def impacts_check_sql(published_run) -> str:
    """갱신한 사건의 종목 영향이 전부 이번 발행 실행의 프로필을 가리키는가."""
    return f"""select count(*) as rows, count(distinct x.event_version_id) as events, count(x.impact_score) as scored,
       count(*) filter (where x.profile_id is not null and p.model_run_id is distinct from {lit(published_run)}::uuid) as stale_profile
  from air.event_instrument_impacts x left join air.event_sector_impact_profiles p on p.profile_id = x.profile_id
 where x.rule_version = {lit(IMPACT_RULE)}"""


def verify_sql(source_run, published_run, rules, horizons) -> str:
    """발행 행이 원본에서 다시 계산한 값과 같은지, 몇 행인지."""
    return f"""with {calc_cte(source_run, rules, horizons)},
pub as (select * from air.event_sector_impact_profiles where model_run_id = {lit(published_run)}::uuid)
select count(*) filter (where p.profile_id is null) as only_calc,
       count(*) filter (where k.sector_id is null) as only_published,
       count(*) filter (where p.profile_id is not null and k.sector_id is not null) as matched,
       count(*) filter (where p.profile_id is not null and k.sector_id is not null and (
            k.sample_count, k.median_abs_car_bps, k.mean_signed_car_bps, k.relative_reaction, k.importance_score,
            k.calendar_stars, k.calendar_is_proxy, k.estimate_status, k.benchmark_code) is distinct from (
            p.sample_count, p.median_abs_car_bps, p.mean_signed_car_bps, p.relative_reaction, p.importance_score,
            p.calendar_stars, p.calendar_is_proxy, p.estimate_status, p.benchmark_code)) as value_mismatch,
       count(*) filter (where p.importance_score is not null) as scored_rows,
       count(distinct split_part(coalesce(k.variant_key, p.variant_key), '|', 2)) as cohorts
  from calc k full join pub p using (type_code, sector_id, variant_key, horizon)"""


def connect():
    url = os.environ.get("AIR_REACTION_DATABASE_URL")
    if not url:
        raise SystemExit("AIR_REACTION_DATABASE_URL 을 설정하세요 (load_storage.py 와 같다). 값은 출력하지 않는다.")
    import psycopg
    return psycopg.connect(url, connect_timeout=15)


def latest_runs(cur):
    cur.execute("""select distinct on (method->>'analysis_kind') method->>'analysis_kind', model_run_id::text, model_version
                     from air.impact_model_runs
                    where method->>'analysis_kind' in ('market_raw','sector_raw','sector_market_adjusted')
                    order by method->>'analysis_kind', (method->>'analyzed_at')::timestamptz desc""")
    return {k: (r, v) for k, r, v in cur.fetchall()}


def summary_sql(published_run) -> str:
    return f"""select horizon, estimate_status, count(*), min(relative_reaction), max(relative_reaction)
                 from air.event_sector_impact_profiles where model_run_id = {lit(published_run)}::uuid
                group by 1, 2 order by 1, 2"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--sql-only", action="store_true")
    g.add_argument("--dry-run", action="store_true")
    ap.add_argument("--source-run-id", default=None, help="원본 시장조정 실행 (기본: 가장 최근)")
    ap.add_argument("--out", type=Path, default=HERE / "out")
    args = ap.parse_args()
    rules, horizons, calendar_rule = load_rules()

    conn = None if args.sql_only else connect()
    if args.source_run_id:
        source = args.source_run_id
    elif conn is None:
        raise SystemExit("--sql-only 에는 --source-run-id 를 준다 (DB 에 묻지 않으므로).")
    else:
        with conn.cursor() as cur:
            runs = latest_runs(cur)
        if "sector_market_adjusted" not in runs:
            raise SystemExit("운영 DB 에 시장조정 실행이 없다. load_storage.py 를 먼저 돌리세요.")
        source = runs["sector_market_adjusted"][0]
    published = str(uuid.uuid5(uuid.NAMESPACE_URL, f"AIR:{PUBLISH_RULE}:{source}"))
    run_row = {"dataset_version": f"sector-market-adjusted {source} + {calendar_rule}",
               "method": {"scale": "none", "note": "importance_score 는 비운다 (2026-12-08, 마이그레이션 23). 반응 크기는 relative_reaction",
                          "usable_rule": f"보류 상태 아님, 표본>={MIN_EVENTS}, 배율·|CAR| 중앙값 있음 -> ready",
                          "calendar_rule": f"{calendar_rule} (einfomax 글로벌모니터, family 단위) -> calendar_stars 열에 따로",
                          "status_rule": "ready / 측정 못 씀 + 달력(대용 아님) -> research_prior / 그 밖 low_sample",
                          "variant_key": "<FAMILY>|<cohort>", "source_model_run": source,
                          "excluded": "시장지수(001·101)는 sector_kind 가 'sector' 고정이라 발행하지 않는다",
                          "publisher": "analysis/event-reaction/publish_sector_impact.py"}}
    sql = build_publish_sql(source, published, run_row, rules, horizons)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "publish_sector_impact.sql").write_text(sql + "commit;\n", encoding="utf-8")
    print(f"원본 {source} → 발행 {published}")
    if args.sql_only:
        print("SQL:", args.out / "publish_sector_impact.sql")
        return

    with conn:
        with conn.cursor() as cur:
            cur.execute(sql.replace("begin;\n", "", 1))
            cur.execute(verify_sql(source, published, rules, horizons))
            check = dict(zip([d.name for d in cur.description], cur.fetchone()))
            cur.execute(impacts_check_sql(published))
            impacts = dict(zip([d.name for d in cur.description], cur.fetchone()))
            cur.execute(summary_sql(published))
            summary = [list(map(lambda v: float(v) if hasattr(v, "as_tuple") else v, r)) for r in cur.fetchall()]
        ok = (check["only_calc"] == 0 and check["only_published"] == 0 and check["value_mismatch"] == 0
              and check["matched"] > 0 and check["scored_rows"] == 0
              and impacts["stale_profile"] == 0 and impacts["scored"] == 0)
        for r in summary:
            print("  ", r)
        print("검증:", json.dumps(check))
        print("종목 영향:", json.dumps(impacts))
        if args.dry_run or not ok:
            conn.rollback()
            if not ok:
                raise SystemExit("검증 실패 → 되돌렸다.")
            print("--dry-run: 되돌렸다. 운영 DB 는 바뀌지 않았다.")
            return
        conn.commit()
    result = {"published_at": datetime.now(KST).isoformat(), "source_model_run": source, "published_model_run": published,
              "check": check, "impacts": impacts, "summary": summary}
    write_json(args.out / "publish_sector_impact.json", result)
    print("발행 완료. 종목 영향도 갱신했다. db/queries/instrument_impact.sql 이 이 실행을 쓴다 (published_at 최신).")


if __name__ == "__main__":
    main()
