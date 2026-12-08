-- ============================================================================
-- 23. 반응성 별점을 없앤다 (거시·공시 공통)
--
-- 작성: 2026-12-08. **운영 DB 적용 (2026-12-08 10:17, Supabase 이력 23_drop_reaction_stars).** 실증 별점 3,380행을 비웠다.
--
-- 왜
--   반응 배율을 별 1~3 으로 접으면, 측정이 거의 같아도 계산 방식만 바뀌면 경계(1.2·1.5배)를 넘나들며 별이 바뀐다
--   (공시: 자사주처분 1.19 ↔ 1.21, 자사주신탁체결 대형 ★2 는 위약 45건 분모 잡음). 그래서 반응성으로 매기는 별점을 쓰지 않는다.
--   반응 크기는 숫자 그대로 둔다: 배율(reaction_multiple / relative_reaction), 신뢰구간, 표본 수.
--   달력 별점(calendar-importance-v1)은 반응성이 아니라 발표 자체의 정적 우선순위라 남긴다. 다만 반응과 섞지 않고 따로 둔다.
--
-- 바뀌는 것
--   1) index_reaction_profiles.stars        값을 지우고, 다시 넣지 못하게 막는다 (15번 이전 상태)
--   2) event_sector_impact_profiles
--        importance_score                   새 발행(reaction-profile-v1)부터 비운다. 결합 별점(combined-stars-v1) 발행분은 기록으로 남는다
--        calendar_stars / calendar_is_proxy  새 열. 달력 별점을 반응과 섞지 않고 따로 싣는다
--        'ready' 조건                        importance_score 를 요구하지 않는다 (반응 측정이 있으면 ready)
--   3) event_instrument_impacts             점수 없이도 업종 프로필(profile_id)을 가리킬 수 있게 한다
--                                           (지금은 impact_score 가 NULL 이면 impact_basis 가 'unscored' 여야 한다)
--   공시 반응 테이블(22번)은 별점 열 없이 다시 만든다 → 22_disclosure_reaction.sql 머리말
--
-- 적용 뒤 순서
--   publish_sector_impact.py (reaction-profile-v1 발행 + 이미 계산된 종목 영향 갱신)
--   앱(TDK)·흐름 7 이 별점을 읽는 곳을 배율로 바꾼다
--
-- 되돌리기
--   15번을 다시 적용하고, 2)·3) 의 제약을 아래 '이전 제약' 으로 되돌린다. 새 열은 지워도 된다.
--     이전 event_sector_impact_profiles_check:
--       check (estimate_status <> 'ready' or (sample_count > 0 and importance_score is not null
--              and median_abs_car_bps is not null and relative_reaction is not null))
--     이전 event_instrument_impacts_check: check ((impact_basis = 'unscored') = (impact_score is null))
-- ============================================================================

begin;

-- 1) 실증 반응 별점
alter table air.index_reaction_profiles drop constraint index_reaction_profiles_stars_check;
update air.index_reaction_profiles set stars = null where stars is not null;
alter table air.index_reaction_profiles
  add constraint index_reaction_profiles_stars_check check (stars is null);
comment on column air.index_reaction_profiles.stars is
  '쓰지 않는다 (마이그레이션 23, 2026-12-08). 반응 크기는 reaction_multiple 과 ci95_low·ci95_high 로 본다.';

-- 2) 업종 중요도
alter table air.event_sector_impact_profiles
  add column calendar_stars    smallint check (calendar_stars between 1 and 3),
  add column calendar_is_proxy boolean;

alter table air.event_sector_impact_profiles drop constraint event_sector_impact_profiles_check;
alter table air.event_sector_impact_profiles
  add constraint event_sector_impact_profiles_check
      check (estimate_status <> 'ready'
             or (sample_count > 0
                 and median_abs_car_bps is not null
                 and relative_reaction is not null));

comment on column air.event_sector_impact_profiles.importance_score is
  'reaction-profile-v1(2026-12-08)부터 비운다 (NULL). 값이 있는 것은 combined-stars-v1 발행분(실증 별점과 달력 별점의 평균)뿐이다.';
comment on column air.event_sector_impact_profiles.calendar_stars is
  '달력 별점 1~3 (calendar-importance-v1, family 단위). 반응 측정이 아니라 발표 자체의 정적 우선순위. 업종마다 같은 값이다.';
comment on column air.event_sector_impact_profiles.calendar_is_proxy is
  '달력 별점을 다른 원천에서 빌려 왔는가 (GNI←GDP, HOUSING←미국 FHFA).';
comment on column air.event_sector_impact_profiles.relative_reaction is
  '발표 구간 반응 배율 (평소 대비). 정렬·표시에 쓰는 반응 크기는 이 값이다.';

-- 3) 종목 영향
alter table air.event_instrument_impacts drop constraint event_instrument_impacts_check;
alter table air.event_instrument_impacts
  add constraint event_instrument_impacts_check
      check (impact_basis <> 'unscored' or impact_score is null);
comment on column air.event_instrument_impacts.impact_score is
  'sector-profile-v2(2026-12-08)부터 비운다. 반응 크기는 profile_id 가 가리키는 event_sector_impact_profiles.relative_reaction 으로 본다.';

commit;
