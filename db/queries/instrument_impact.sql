-- ============================================================================
-- 사건 → 종목 중요도 (event_instrument_impacts 채우기)
--
-- 흐름 4가 쓰는 마지막 연결이다. 업종 프로필의 점수를 그 시점 업종에 속한 종목으로 내린다.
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
--   cohort  = 'without_other_ecos_in_window'  단독 구간. 전체 구간 배율을 지표 고유
--             영향도로 쓰면 안 된다 (수출입 2일 구간은 59회 중 47회가 다른 발표와 겹친다).
--   horizon = '1d'                            흐름 5가 장마감 후 일 1회 돈다.
--   model   = 'combined-stars-v1'             실증+달력 결합 발행본.
--
-- 점수가 없으면 impact_basis='unscored', impact_score=NULL. **0 이 아니다.**
--
-- 쓰는 법: :event_version_id 하나만 채운다.
-- ============================================================================

-- 지표 → family. schedule_family.py 의 INDICATOR_TO_FAMILY 와 같아야 한다.
-- M2 는 대응하는 반응 분석 family 가 없어 빠져 있다 (조인에서 탈락 → 점수 없음).
with ind(indicator, family) as (values
  ('RATE_DECISION','RATE'), ('RATE_MEETING','RATE'),
  ('PPI','PPI'), ('CPI','CPI'), ('GDP','GDP'), ('GNI','GNI'), ('BOP','BOP')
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
       case when p.importance_score is null then 'unscored' else 'sector_profile' end,
       p.importance_score,
       case when t.family is null
              then '일정 키에 대응하는 반응 분석 family 가 없다'
            when p.importance_score is null
              then '업종 프로필에 점수 없음 (' || t.family || ')'
            else '업종 ' || e.name || ' 결합 별점 ' || p.importance_score::text
                 || ' (' || p.estimate_status || ', 표본 ' || p.sample_count || ')' end,
       now()
  from target t
  join air.instrument_classifications c
    on c.scheme = 'KRX_SECTOR_INDEX' and c.known_to is null and c.valid_to is null
  join air.instruments i on i.instrument_id = c.instrument_id
  join air.entities e on e.entity_id = c.entity_id
  left join air.event_sector_impact_profiles p
    on p.type_code    = t.type_code
   and p.sector_id    = c.entity_id
   and p.variant_key  = t.family || '|without_other_ecos_in_window'
   and p.horizon      = '1d'
   and p.model_run_id = (select model_run_id from air.impact_model_runs
                          where model_version = 'combined-stars-v1'
                            and published_at is not null
                          order by published_at desc limit 1)
on conflict (event_version_id, instrument_id, horizon, rule_version) do nothing;

-- 확인
select coalesce(impact_score::text,'점수없음') as 결합별점, impact_basis, count(*) as 종목
  from air.event_instrument_impacts
 where event_version_id = :event_version_id and rule_version = 'sector-profile-v1'
 group by 1,2 order by 1;
