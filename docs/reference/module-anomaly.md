# AIR 시세 알림 감지 검증 파이프라인

일봉 parquet(수정주가)으로 초과수익률 기반 이상치 판정 규칙을 검증합니다.

## 실행
```
pip install -r requirements.txt
python test_detect.py
python run_validation.py --config config.json
```

## 입력 (데이터 계약)
- `../data/raw/hist_daily/<code>.parquet`: `date`, `close` (수정주가, 종목 일봉)
- `../data/raw/index_daily/<001|101>.parquet`: `date`, `close` (코스피, 코스닥 종가; 원본은 100배 정수)

## 판정 규칙
- 초과수익률 eps_t = log 수익률(종목) − log 수익률(지수)
- z_t = (eps_t − 중앙값) / (1.4826 × MAD), 중앙값과 MAD는 t 이전 N일만 사용
- 방향별 히스테리시스: z ≥ k_on이면 알림 후 ARMED→TRIGGERED, z < k_off이면 재무장, 알림 후 cooldown 거래일 재알림 금지

## 선택과 평가
- 선택 구간에서 (N, k_on, k_off, cooldown) 격자를 돌려 선택 규칙을 만족하는 조합 중 다음 거래일 |eps| 상승비(pooled lift)가 가장 높은 조합을 고릅니다.
- 선택 규칙: 종목당 월 알림 수 중앙값이 `selection_rule` 범위 안이어야 합니다. 범위는 잠정값이며 config에서 바꿀 수 있습니다.
- 평가 구간에는 고른 조합 하나만 적용합니다. 한투식(원수익률 ±5%)과 무작위 날짜 대조군을 같이 봅니다.

## 출력 (`out/`)
- `grid_selection.csv`: 선택 구간 격자 결과
- `eval_per_stock.csv`: 종목별 평가 구간 알림 수와 월 빈도 (우리 규칙 vs 한투식)
- `eval_alerts.csv`: 평가 구간 알림 목록
- `report.json`: 선택된 파라미터, 요약, 무작위 대조 결과

## 한계
- 일봉 종가 기준입니다. 장중 판정은 다루지 않습니다.
- 파일럿 10종목이라 표본이 작습니다. 확장 시 종목군별로 다시 검증해야 합니다.
- 상장폐지 종목은 포함되어 있지 않습니다 (생존 편향).
- 종목 수가 늘면 파이썬 루프가 느려집니다. 그때 벡터화 또는 numba를 검토합니다.
