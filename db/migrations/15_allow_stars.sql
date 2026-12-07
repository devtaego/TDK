-- ============================================================================
-- 15. index_reaction_profiles.stars 를 쓸 수 있게 한다
--
-- 작성: 2026-12-06.
--
-- 지금까지 무엇이 막혀 있었나
--   CHECK (stars IS NULL) 이 걸려 있었다. 별점 규칙이 정해지기 전에 **설익은 값이
--   서비스로 새는 것을 막는 장치**였다. 문서에도 "별점은 전부 NULL" 로 적혀 있었다.
--
--   의도적인 자물쇠였고, 좋은 설계였다. 규칙이 확정됐으니 자물쇠를 바꿔 끼운다.
--
-- 확정된 규칙 (analysis/event-reaction/publish_importance.py, stars-v1)
--   표본 10건 미만 또는 배율 없음            → 보류 (NULL)
--   신뢰구간 하단 > 1 그리고 배율 >= 1.5     → 3
--   배율 >= 1.2                              → 2
--   그 외                                     → 1
--
--   **0 은 없다.** 보류는 NULL 이다. 그래서 새 제약은 1~3 만 받는다.
--
-- 되돌리기
--   별점을 다시 비우려면 값을 지우고 옛 제약으로 돌린다.
--     update air.index_reaction_profiles set stars = null;
--     alter table air.index_reaction_profiles
--       drop constraint index_reaction_profiles_stars_check,
--       add  constraint index_reaction_profiles_stars_check check (stars is null);
-- ============================================================================

alter table air.index_reaction_profiles
  drop constraint index_reaction_profiles_stars_check;

alter table air.index_reaction_profiles
  add constraint index_reaction_profiles_stars_check
      check (stars is null or (stars >= 1 and stars <= 3));

comment on column air.index_reaction_profiles.stars is
  '실증 반응 별점 1~3 (stars-v1). 보류는 NULL — 0 이 아니다. 달력 중요도와 합친 값은 '
  'air.event_sector_impact_profiles.importance_score 에 있다.';
