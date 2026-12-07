# 장중 이상치 프로토타입

규칙·결정·결과는 상위 [README](../README.md)에 있다. 여기는 실행 방법만.
종가 기준: **KRX 정규장 15:30 종가.** 애프터마켓은 쓰지 않는다 (추후 발전 방향).

## 실행 순서 (채택안 v4b)
```
# 앞단: shared/market-data 의 10 (정규장 종가) → 13 (β) 가 AIR_DATA_ROOT 에 있어야 한다
python build_z.py    <AIR_DATA_ROOT> ./z2 codes.txt   # v3 z (비교용)
python build_z_v4.py <AIR_DATA_ROOT> ./z4 codes.txt   # v4a·v4b z. 이미 만든 종목은 건너뛴다 (종목당 약 1.5초)
python v4_eval.py                                     # v3·v4a·v4b 비교 + 채택값 → thresholds_v4.json
```
`v4_eval.py`는 `../../05-anomaly-daily/config.json`의 `params.k_on`을 예산 기준으로 읽는다.
`z2/`, `z4/`는 parquet이라 저장소에 없다 (`.gitignore`).

## 파일
| 파일 | 내용 |
|---|---|
| `thresholds_v4.json` | **채택안.** 구간, 규모군별 k, 예산 |
| `compare_v3_v4.csv` | 세 버전 비교 (같은 예산·표본·잣대) |
| `per_bar_v4.csv` | v4b 봉별 k 곡선 |
| `build_z.py`, `v3.py`, `v3_eval.py`, `thresholds_v3.json`, `per_bar.csv`, `segments.json` | v3: β=1, 봉 분산 합 (비교용) |
| `thresholds.py`, `robust.py`, `thresholds.json`, `thresholds_eval.csv` | v2: 수동 6구간 (비교용) |
| `v1_gap_included/` | v1: 시가 갭 포함 (비교용) |
| `codes.txt`, `kospi_min5_universe.csv` | 검증 종목 (코스피 보통주 + 코스닥 파일럿 4) |
