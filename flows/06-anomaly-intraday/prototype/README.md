# 장중 이상치 — 현재판 코드

규칙·결정·결과는 상위 [README](../README.md)에 있다. 여기는 실행 방법만.
운영 코드(새벽 기준·장중 판정)는 상위 폴더다. 운영판은 여기 `thresholds.json` 을 읽고, `build_z.py` 와 같은 값을 내는지 `../check_equivalence.py` 로 대조한다.
종가 기준: **KRX 정규장 15:30 종가.** 애프터마켓은 쓰지 않는다 (추후 발전 방향).

## 실행 순서
```
# 앞단: shared/market-data 의 10 (정규장 종가) → 13 (β) 산출물이 AIR_DATA_ROOT 에 있어야 한다
python build_z.py <AIR_DATA_ROOT> ./z codes.txt     # 종목·날짜·슬롯별 분자와 척도. 이미 만든 종목은 건너뛴다 (780종목 약 3분)
python select_thresholds.py ./z                     # 구간·규모군별 k 선택과 평가 → thresholds.json
```
`select_thresholds.py`는 `../../05-anomaly-daily/config.json`의 `params.k_on`을 알림 예산 기준으로 읽는다.
`z/`는 parquet이라 저장소에 없다 (`.gitignore`).

## 파일
| 파일 | 내용 |
|---|---|
| `thresholds.json` | **채택 기준값.** 구간, 규모군별 k, 예산, 호가 하한 배수 (m = 0) |
| `per_bar.csv` | 봉별 k 곡선 (구간 분할의 근거) |
| `floor_comparison.csv` | 호가 단위 하한 m = 0, 0.5, 1, 2, 3 비교. 차이가 잡음 수준이라 하한을 쓰지 않는다 |
| `compare_v3_v4.csv` | 이전판(v3 β=1, v4a) 대비 비교 기록. 생성 코드는 커밋 `a6ef167` |
| `codes.txt` | 검증 종목 (코스피 보통주 + 코스닥 파일럿 4) |
