-- ============================================================================
-- 17. 마이그레이션 16 을 되돌린다 ('ready' 에 median_abs_car_bps 를 다시 요구)
--
-- 작성: 2026-12-06.
--
-- 왜 16 을 넣었고 왜 되돌리나
--   16 은 "별점이 매겨진 1,402행 중 718행에 median_abs_car 가 없다" 를 근거로
--   'ready' 요건에서 median_abs_car_bps 를 뺐다. **그 집계가 틀렸다.**
--   1,402 은 원본 분석 실행 **세 개를 합친** 수였다.
--
--     daily-sector-market-model-v4 (발행 대상)  별점 684건, 전부 CAR 있음
--     daily-full-ecos-sector-v3   (시장조정 전) 별점 684건, CAR 없음
--     daily-full-ecos-reaction-v2 (시장지수)    별점  34건, CAR 없음
--
--   실제로 발행한 v4 는 별점이 있는 행 전부에 CAR 이 있다. 16 은 필요하지 않았고,
--   데이터 무결성 검사만 약해졌다. 되돌린다.
--
-- 안전성
--   현재 'ready' 행 684건 모두 median_abs_car_bps 가 NOT NULL 이라 그대로 통과한다.
--
-- 나중에 v3(시장조정 전 자체 반응)를 발행하려면 이 결정을 다시 해야 한다.
--   그때는 ① CAR 을 함께 산출하거나 ② 그 행들을 'research_prior' 로 보내거나
--   ③ 16 처럼 요건을 완화하거나 중에서 고른다. 근거를 보고 고르면 된다.
-- ============================================================================

alter table air.event_sector_impact_profiles
  drop constraint event_sector_impact_profiles_check;

alter table air.event_sector_impact_profiles
  add constraint event_sector_impact_profiles_check
      check (estimate_status <> 'ready'
             or (sample_count > 0
                 and importance_score is not null
                 and median_abs_car_bps is not null
                 and relative_reaction is not null));

comment on column air.event_sector_impact_profiles.median_abs_car_bps is
  '발표 구간 |CAR| 중앙값 (bps). estimate_status=''ready'' 면 NOT NULL 이어야 한다.';
