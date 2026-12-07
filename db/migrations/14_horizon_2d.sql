-- ============================================================================
-- 14. horizon 에 '2d' 추가
--
-- 작성: 2026-12-06.
--
-- 왜 필요한가
--   반응 분석은 AR(1거래일)과 CAR(2거래일)을 낸다. air.index_reaction_profiles 의
--   horizon_days 는 1 과 2 이고, 6,624행 중 절반이 2일 행이다.
--   그런데 발행 테이블의 CHECK 는 '30m','close','1d','3d' 만 받아서
--   **2일 행을 올릴 자리가 없었다.** '3d' 로 밀어 넣으면 2일 결과가 3일로 기록된다.
--
--   2일 구간은 버릴 수 없는 자료다. 발표 중복 통제가 2일 기준으로 측정돼 있다
--   (수출입 59회 중 47회 구간에 다른 대상 발표가 들어간다).
--
-- 왜 세 테이블인가
--   air.event_instrument_impacts 는 (profile_id, type_code, horizon) 복합 외래키로
--   air.event_sector_impact_profiles 를 참조한다. 프로필 쪽만 '2d' 를 받으면
--   2일 프로필을 가리키는 종목 영향 행을 만들 수 없다.
--   air.exposure_results 도 같은 눈금의 horizon 을 유니크 키
--   (event_version_id, snapshot_id, horizon, rule_version) 에 갖는다. 종목 영향이 2일인데
--   노출 결과가 2일을 못 받으면 고객별 계산을 기록할 수 없다. 셋을 같이 늘린다.
--
--   적용 이력 주의: 운영 DB에는 앞의 두 테이블을 'horizon_2d' 로 먼저 적용한 뒤
--   exposure_results 가 빠진 것을 발견해 'horizon_2d_exposure' 로 따로 적용했다.
--   이 파일은 세 테이블을 함께 담고 있으므로 새 DB에서는 한 번에 끝난다.
--
-- 안전성
--   CHECK 를 넓히는 변경이다. 기존 행은 전부 통과한다 (두 테이블 모두 현재 0건).
--   값을 지우거나 바꾸지 않는다.
--
-- 되돌리기
--   '2d' 행이 없을 때만 되돌릴 수 있다.
--     alter table air.event_sector_impact_profiles
--       drop constraint event_sector_impact_profiles_horizon_check,
--       add  constraint event_sector_impact_profiles_horizon_check
--            check (horizon in ('30m','close','1d','3d'));
--   (event_instrument_impacts, exposure_results 도 같은 방식)
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. 발행 프로필
-- ---------------------------------------------------------------------------
alter table air.event_sector_impact_profiles
  drop constraint event_sector_impact_profiles_horizon_check;

alter table air.event_sector_impact_profiles
  add constraint event_sector_impact_profiles_horizon_check
      check (horizon = any (array['30m','close','1d','2d','3d']));

-- ---------------------------------------------------------------------------
-- 2. 종목 영향 (복합 외래키로 위 테이블과 묶여 있다)
-- ---------------------------------------------------------------------------
alter table air.event_instrument_impacts
  drop constraint event_instrument_impacts_horizon_check;

alter table air.event_instrument_impacts
  add constraint event_instrument_impacts_horizon_check
      check (horizon = any (array['30m','close','1d','2d','3d']));

-- ---------------------------------------------------------------------------
-- 3. 고객별 노출 결과 (같은 눈금의 horizon 을 유니크 키에 갖는다)
-- ---------------------------------------------------------------------------
alter table air.exposure_results
  drop constraint exposure_results_horizon_check;

alter table air.exposure_results
  add constraint exposure_results_horizon_check
      check (horizon = any (array['30m','close','1d','2d','3d']));

-- ---------------------------------------------------------------------------
-- 4. 눈금을 사람이 읽을 수 있게 남긴다
--    '1d' = AR(1거래일), '2d' = CAR(2거래일). 'close' 와 '30m' 은 장중용으로 예약돼 있고
--    지금 분석은 내지 않는다. '3d' 도 현재 미사용이다.
-- ---------------------------------------------------------------------------
comment on column air.event_sector_impact_profiles.horizon is
  '반응 측정 구간. 1d=AR(1거래일), 2d=CAR(2거래일). 30m/close 는 장중용 예약, 3d 미사용.';

comment on column air.event_instrument_impacts.horizon is
  '반응 측정 구간. 상위 프로필의 horizon 과 같아야 한다 (복합 외래키).';

comment on column air.exposure_results.horizon is
  '반응 측정 구간. event_instrument_impacts 의 horizon 과 같은 눈금이다. 1d=AR(1거래일), 2d=CAR(2거래일).';
