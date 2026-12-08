-- ============================================================================
-- 사건 → 종목 중요도 (event_instrument_impacts 채우기)
--
-- 흐름 4가 쓰는 마지막 연결이다. 업종 프로필을 그 시점 업종에 속한 종목으로 내린다.
--
-- 2026-12-08 (마이그레이션 23): 점수를 싣지 않는다. impact_score 는 NULL 이고, 종목은 profile_id 로
-- 업종 프로필(반응 배율 relative_reaction, 표본, 상태, 달력 별점)을 가리킨다. 반응성으로 별점을 매기지 않는다.
--
--   event_versions.type_code + events.case_key(지표) ──┐
--   instrument_classifications (그 시점)              ──┼→ event_sector_impact_profiles
--   instruments                                       ──┘      └→ event_instrument_impacts
--
-- family 는 더 이상 인자가 아니다 (2026-12-06)
--   `events.case_key` 가 구조화되어 있다: KR:<기관>:<지표>:<기간>:<단계>
--   3번째 세그먼트가 지표이고 그것이 family 다. 제목을 파싱하지 않는다.
--
--     KR:BOK:PPI:2026-11:preliminary      → PPI
--     KR:MODS:CPI:2026-12:release         → CPI
--     KR:BOK:RATE_DECISION:2026-11-26     → RATE
--
--   지표 어휘는 flows/02-calendar-sync/schedule_family.py 가 정본이고,
--   수집기가 새 지표를 내면 거기서 멈춘다. 아래 매핑도 같이 고친다.
--
-- 고정한 변형 (왜 이것인가)
--   cohort  = 'without_macro_and_disclosure_in_window'  거시 발표 + 섹터 공시 겹침을 뺀 단독 구간
--             (2026-12-07 최종 결과 묶음으로 확정). 전체 구간 배율을 지표 고유 영향도로 쓰면
--             안 된다 (수출입 2일 구간은 59회 중 47회가 다른 발표와 겹친다).
--   horizon = '1d'                            흐름 5가 장마감 후 일 1회 돈다.
--   model   = 'reaction-profile-v1'           업종 반응 발행본 (별점 없음. 전에는 combined-stars-v1)
--
-- 업종 프로필을 찾으면 impact_basis='sector_profile'(점수 NULL), 못 찾으면 'unscored'.
--
-- 다시 돌리면 갱신한다 (2026-12-07). 같은 (사건 버전, 종목, horizon, rule_version) 행이 있으면
-- 점수·근거·프로필이 달라졌을 때만 고치고 computed_at 을 새로 찍는다. 같으면 건드리지 않는다.
-- 업종 반응을 새로 발행하면 publish_sector_impact.py 가 이 파일을 읽어 이미 계산된 사건 전부에 다시 돌린다
-- (아래 `where ev.event_version_id = :event_version_id` 한 줄만 바꿔서. 그 줄을 고치면 스크립트도 고친다).
--
-- 쓰는 법: :event_version_id 하나만 채운다.
-- ============================================================================

-- 지표 → family. schedule_family.py 의 INDICATOR_TO_FAMILY 와 같아야 한다.
-- M2 는 대응하는 반응 분석 family 가 없어 빠져 있다 (조인에서 탈락 → 점수 없음).
with ind(indicator, family) as (values
  ('RATE_DECISION','RATE'), ('RATE_MEETING','RATE'),
  ('PPI','PPI'), ('CPI','CPI'), ('GDP','GDP'), ('GNI','GNI'), ('BOP','BOP'),
  ('LABOR','LABOR'), ('INDUSTRY','INDUSTRY'), ('NATIONAL_ACCOUNTS','NATIONAL_ACCOUNTS')  -- 2026-12-08 추가
),
target as (
  select ev.event_version_id, ev.type_code, i2.family
    from air.event_versions ev
    join air.events e on e.event_id = ev.event_id
    left join ind i2 on i2.indicator = split_part(e.case_key, ':', 3)
   where ev.event_version_id = :event_version_id
)
insert into air.event_instrument_impacts
  (event_version_id, type_code, instrument_id, profile_id, horizon,
   rule_version, impact_basis, impact_score, rationale, computed_at)
select t.event_version_id, t.type_code, i.instrument_id, p.profile_id, '1d',
       'sector-profile-v1',
       case when p.profile_id is null then 'unscored' else 'sector_profile' end,
       null::numeric,
       case when t.family is null
              then '일정 키에 대응하는 반응 분석 family 가 없다'
            when p.profile_id is null
              then '업종 프로필 없음 (' || t.family || ')'
            when p.estimate_status = 'ready'
              then '업종 ' || e.name || ' 반응 배율 ' || round(p.relative_reaction, 2)::text
                   || '배 (표본 ' || p.sample_count || ')'
            else '업종 ' || e.name || ' 반응 측정 부족 (' || p.estimate_status || ', 표본 '
                 || coalesce(p.sample_count, 0) || ')' end,
       now()
  from target t
  join air.instrument_classifications c
    on c.scheme = 'KRX_SECTOR_INDEX' and c.known_to is null and c.valid_to is null
  join air.instruments i on i.instrument_id = c.instrument_id
  join air.entities e on e.entity_id = c.entity_id
  left join air.event_sector_impact_profiles p
    on p.type_code    = t.type_code
   and p.sector_id    = c.entity_id
   and p.variant_key  = t.family || '|without_macro_and_disclosure_in_window'
   and p.horizon      = '1d'
   and p.model_run_id = (select model_run_id from air.impact_model_runs
                          where model_version = 'reaction-profile-v1'
                            and published_at is not null
                          order by published_at desc limit 1)
on conflict (event_version_id, instrument_id, horizon, rule_version) do update
   set type_code = excluded.type_code, profile_id = excluded.profile_id, impact_basis = excluded.impact_basis,
       impact_score = excluded.impact_score, rationale = excluded.rationale, computed_at = excluded.computed_at
 where (event_instrument_impacts.profile_id, event_instrument_impacts.impact_basis,
        event_instrument_impacts.impact_score, event_instrument_impacts.rationale)
       is distinct from (excluded.profile_id, excluded.impact_basis, excluded.impact_score, excluded.rationale);

-- 확인
select x.impact_basis, p.estimate_status, count(*) as 종목, min(p.relative_reaction) as 최소배율, max(p.relative_reaction) as 최대배율
  from air.event_instrument_impacts x left join air.event_sector_impact_profiles p on p.profile_id = x.profile_id
 where x.event_version_id = :event_version_id and x.rule_version = 'sector-profile-v1'
 group by 1,2 order by 1,2;
