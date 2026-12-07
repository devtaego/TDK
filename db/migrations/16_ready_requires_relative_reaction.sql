-- ============================================================================
-- 16. 발행 프로필의 'ready' 요건에서 median_abs_car_bps 를 뺀다
--
-- 작성: 2026-12-06.
--
-- 옛 제약
--   estimate_status = 'ready' 이면 sample_count > 0 이고
--   importance_score, median_abs_car_bps, relative_reaction 이 모두 NOT NULL 이어야 했다.
--
-- 왜 바꾸나
--   실제 분석 결과를 보면 별점이 매겨진 1,402행 중 **718행에 median_abs_car 가 없다.**
--   CAR 관측일이 잡히지 않은 조합이다. 그런데 별점의 근거는 median_abs_car 가 아니라
--   **반응 배율(relative_reaction)과 그 신뢰구간**이다. 배율이 있고 표본이 10건 이상이면
--   별점은 측정에 근거한 값이다.
--
--   옛 제약을 그대로 두면 그 718행을 'ready' 로 보낼 수 없고, 'research_prior'(사전값)나
--   'low_sample'(표본 부족) 로 보내야 한다. **둘 다 사실과 다른 표기다.**
--   측정에 근거한 값을 사전값이라고 적으면 나중에 읽는 사람이 속는다.
--
--   그래서 'ready' 의 요건에서 median_abs_car_bps 만 뺀다. 서술 통계이고 점수의 근거가
--   아니다. importance_score 와 relative_reaction, sample_count 는 그대로 요구한다.
--
-- 바꾸지 않는 것
--   median_abs_car_bps >= 0 제약은 그대로다. 값이 있으면 음수일 수 없다.
--
-- 되돌리기
--   alter table air.event_sector_impact_profiles
--     drop constraint event_sector_impact_profiles_check,
--     add  constraint event_sector_impact_profiles_check
--          check (estimate_status <> 'ready' or (sample_count > 0
--                 and importance_score is not null and median_abs_car_bps is not null
--                 and relative_reaction is not null));
--   되돌리기 전에 median_abs_car_bps 가 NULL 인 'ready' 행을 먼저 처리해야 한다.
-- ============================================================================

alter table air.event_sector_impact_profiles
  drop constraint event_sector_impact_profiles_check;

alter table air.event_sector_impact_profiles
  add constraint event_sector_impact_profiles_check
      check (estimate_status <> 'ready'
             or (sample_count > 0
                 and importance_score is not null
                 and relative_reaction is not null));

comment on column air.event_sector_impact_profiles.median_abs_car_bps is
  '발표 구간 |CAR| 중앙값 (bps). 서술 통계다. CAR 관측일이 없는 조합은 NULL 이고, '
  'estimate_status=''ready'' 를 막지 않는다 (마이그레이션 16).';
