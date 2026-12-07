-- ============================================================================
-- 18. anomaly_signals 에 판정 근거 beta 추가 (시장모형)
--
-- 작성: 2026-12-07.
--
-- 왜
--   흐름 5 초과수익률을 시장조정(β=1)에서 시장모형(ε = r_종목 − β·r_지수)으로 바꿨다.
--   코스피 보통주 β 중앙값이 0.30이라 β=1 이면 지수 급변일에 알림이 몰렸다
--   (코스피 보통주 799종목, 평가 구간 급변일 알림 비중 16.9% → β 적용 후 8.1%).
--   daily_check.py 의 근거 컬럼이 15개 → 16개가 됐다. 앱이 "왜 알림인가"를 설명하려면
--   β 가 있어야 excess_return = stock_return − beta × index_return 을 다시 계산할 수 있다.
--
-- 기존 행
--   nullable 로 추가한다. β=1 시절 행은 NULL 로 남는다. param_version 이 바뀌었으므로
--   (price-exret-N60-... → price-exret-beta250d-N60-...) 새 판정과 섞이지 않는다.
-- ============================================================================

alter table air.anomaly_signals
  add column if not exists beta numeric;

comment on column air.anomaly_signals.beta is
  '시장모형 β. 판정일 이전 250거래일 Dimson 회귀 + Vasicek 축소 (shared/market-data/13_build_beta.py). NULL 이면 β=1 시절 판정';
comment on column air.anomaly_signals.excess_return is
  '초과수익률 = stock_return − beta × index_return (beta 가 NULL 이면 β=1)';
