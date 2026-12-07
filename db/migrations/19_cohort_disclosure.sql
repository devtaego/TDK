-- ============================================================================
-- 19. index_reaction_profiles 에 섹터 공시 코호트 추가
--
-- 작성·적용: 2026-12-07 (운영 DB 적용 완료).
--
-- 왜
--   섹터 반응 분석에 섹터 구성 종목의 주가영향 공시 겹침을 더했다 (노출도 >= 20%).
--   최종 결과 묶음을 `without_macro_and_disclosure_in_window` (거시 + 섹터 공시 겹침 제외)로
--   확정했다 → analysis/event-reaction/공시반영_임계치_분석_2026-12-07.md 2절.
--   11번이 cohort 를 3종으로 막아 두어 이 코호트 행을 넣을 수 없다.
--
-- 기존 행
--   그대로 둔다. 12-06 분석본(3개 실행)은 3종 코호트만 갖고 있고, 새 실행(12-07 재분석)이
--   4종을 갖는다. 시장지수(001·101)는 공시 플래그를 넣지 않아 새 코호트 값이 단독 코호트와 같다.
--
-- 적용 순서
--   이 파일 → prepare_storage.py 배치 적재 → complete_storage.py → verify_storage.py
-- ============================================================================
alter table air.index_reaction_profiles drop constraint index_reaction_profiles_cohort_check;
alter table air.index_reaction_profiles add constraint index_reaction_profiles_cohort_check
  check (cohort in ('all_exact_clock','without_other_ecos_in_window','with_other_ecos_in_window',
                    'without_macro_and_disclosure_in_window'));
