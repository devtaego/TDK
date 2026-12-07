# 장중 이상치 프로토타입

규칙·결정·결과는 상위 [README](../README.md)에 있다. 여기는 실행 방법만.

종가 기준: **KRX 정규장 15:30 종가.** 애프터마켓은 쓰지 않는다 (추후 발전 방향).

## 실행 순서
```
python build_z.py <analysis-data>/parquet/prices ./z2 codes.txt   # 종목별 장중 z. 이미 만든 종목은 건너뛴다
python v3.py         # 봉별 기준값 곡선, 이웃 봉 상관, 연속 구간 최적 분할 → per_bar.csv, segments.json
python v3_eval.py    # 6구간 × 규모군별 k 선택 + 평가 → thresholds_v3.json (채택안)
```

## 파일
| 파일 | 내용 |
|---|---|
| `thresholds_v3.json` | **채택안.** 구간, 규모군별 k, 예산 |
| `per_bar.csv` | 봉별 k와 이웃 봉 z 상관 |
| `segments.json` | 분할 수 3~8별 최적 구간 |
| `codes.txt`, `kospi_min5_universe.csv` | 검증 종목 (코스피 보통주 + 코스닥 파일럿 4) |
| `thresholds.py`, `robust.py`, `thresholds.json`, `thresholds_eval.csv` | v2: 수동 6구간 (비교용) |
| `v1_gap_included/` | v1: 시가 갭 포함 (비교용) |

`v3.py`, `v3_eval.py`는 `AIR_DATA_ROOT`(= `analysis-data/parquet/prices`) 아래 `stock_list_full_kiwoom.csv`를 읽는다. `z2/`는 `.gitignore`(parquet)로 저장소에 없으니 `build_z.py`부터 돌린다.
