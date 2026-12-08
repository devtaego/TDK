# _retired — 쓰지 않는 반응성 별점 코드 (2026-12-08)

반응성으로 별점을 매기지 않기로 했다 (공시·거시 공통, 마이그레이션 23).

| 파일 | 하던 일 |
|---|---|
| `publish_importance.py` (+ 테스트) | 실증 별점 `stars-v1`: 배율 ≥1.5·CI 하단 >1 → ★3, ≥1.2 → ★2, 그 외 ★1. `index_reaction_profiles.stars` |
| `combine_importance.py` (+ 테스트) | 결합 별점 `combined-stars-v1`: 실증 별점과 달력 별점의 평균 → `event_sector_impact_profiles.importance_score` |

왜 그만뒀나: 배율을 1~3 으로 접으면 측정이 거의 같아도 계산 방식만 바뀌면 경계(1.2·1.5배)를 넘나들며 별이 바뀐다.
반응 크기는 배율·95% 구간·표본 수 그대로 싣는다. 대신 쓰는 것은 `../publish_sector_impact.py` (`reaction-profile-v1`).

이 폴더는 테스트 탐색에서 빠진다 (`__init__.py` 없음). 기록용이며 지워도 된다.
