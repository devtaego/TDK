# 흐름 4 — 알림 결정과 발송

**미구현.** 코드가 없다. 명세는 [docs/05-alerting.md](../../docs/05-alerting.md)에 있다.

## 들어오는 것
- 흐름 1: 뉴스로 식별된 신규 사건
- 흐름 3: 공식 자료로 확정된 사건
- 흐름 5: 이상치 신호

## 나가는 것
`alert_outbox` → 발송 → `notification_deliveries`

## 전제 — 둘은 채워졌고 둘이 남았다 (2026-12-06)

| 전제 | 테이블 | 현재 |
|---|---|---|
| 사건 중요도 | `event_sector_impact_profiles` | **3,240건** |
| 사건 → 종목 | `instrument_classifications` | **2,680건** (종목영향 8,040건) |
| 포트폴리오 | `portfolio_snapshots`, `positions` | 0건 ← 남음 |
| 관심종목 | `watchlists`, `watchlist_items` | 테이블 적용됨(마이그레이션 12), 0건 |

**관심 종목으로 먼저 끝까지 시험할 수 있다.** 평가금이 필요 없어 계좌 연동 전에도 돈다.

## 정렬 — **확정** (2026-12-06)

| 단계 | 기준 |
|---|---|
| 1차 필터 | `estimate_status='ready'` — 측정 근거 있는 것만 |
| 2차 정렬 | `relative_reaction`(배율) 내림차순 |
| 그 뒤 | `research_prior`(달력 사전값)는 `ready` 전부 뒤에 |
| 제외 | `low_sample` |

결합 별점(`importance_score`)은 **표시용**이고 정렬에 쓰지 않는다. 2026-12-08 부터는 비어 있다 (반응성 별점 제거, 마이그레이션 23). 표시는 배율로 한다.
근거와 숫자는 [docs/05-alerting.md](../../docs/05-alerting.md) 를 본다.

## 발송 결정 — **확정**
**2단계.** ① 우선순위로 1차 필터 → ② 남은 것을 개수 상한으로 2차 제한.
두 값은 `notification_preferences.min_priority`·`daily_cap` 에 사용자별로 있다.

## 먼저 정해야 할 것 (남은 것)
1. 히스테리시스를 사용자 단위로 둘지 종목 단위로 둘지 (현재 종목 단위로 넣었다)
2. 이상치를 사건으로 만들어 같은 발송 경로를 쓸지
3. 관심종목의 우선순위 규칙 (평가금이 없다)
4. 보유 ETF 를 알림에 포함할지 (현재 ETF 는 `instruments` 에 미적재)

전부 [docs/05-alerting.md](../../docs/05-alerting.md)와 [docs/07-open-items.md](../../docs/07-open-items.md)에 있다.

## 구현 시 지킬 것
- 같은 가용 시각의 계좌 스냅샷을 **한 번** 고정해서 계산한다
- 직접·섹터·시장 대상이 겹치면 고유 보유분을 한 번만 집계한다
- 같은 사건으로 여러 종목이 걸리면 알림 한 건에 묶는다
- 점수가 하나도 없으면 우선순위는 `NULL`이다. 0으로 바꾸지 않는다
- `exposure_results`와 `exposure_items`를 같은 트랜잭션에서 계산하고, 분해액 합·중복 배분·기준통화·미확인액을 적재 전에 검증한다
