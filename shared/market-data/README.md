# shared/market-data — 키움 시세 수집·적재

## 스크립트
| 파일 | 역할 |
|---|---|
| `03_kiwoom_daily.py` | 단일 종목 일봉 |
| `04_kiwoom_all_daily.py` | 전 종목 일봉 |
| `05_kiwoom_history_duckdb.py` | 과거 일봉·분봉 → DuckDB 적재 |
| `06_check_min5.py` | 5분봉 점검 |
| `07_check_kiwoom_listing.py` | 종목 목록 (`ka10099` 전체 필드) |
| `08_check_kiwoom_sector_index.py` | 업종 지수 확인. `KIWOOM_LIST_SECTORS=1`이면 업종 목록 출력 |
| `09_kiwoom_index_daily.py` | 업종·시장 지수 일봉 적재 (`ka20006`) |
| `10_build_clean_daily.py` | 분석용 클린 일봉 생성 (플래그만 추가, 행 삭제 없음) |
| `11_kiwoom_daily_update.py` | 일봉·지수·5분봉 일일 갱신. **20:10 이후** 실행 (애프터마켓 종료 후) |
| `regular_close.py` | 정규장 종가·거래량 계산 (`10`이 쓴다). 테스트 `test_regular_close.py` |
| `13_build_beta.py` | 전 종목 일별 시장모형 β → `beta_daily.parquet` (약 25초). 계산은 `beta.py`, 테스트 `test_beta.py` |

**일일 운영 순서**: `11` → `10` → `13` → `flows/05-anomaly-daily/daily_check.py` (모두 20:10 이후)

## 정규장 종가

분석의 종가 기준은 **KRX 정규장 종가 (15:30)** 다. `ka10081` 일봉 종가는 2026-09-14 애프터마켓 시행 후 20:00 가격이므로,
`10`이 클린 파일에 `close_regular`·`volume_regular`·`close_regular_src`를 넣는다.
시행 후 값은 5분봉(`hist_min5/NONE/`)의 정규장 마지막 봉이다. 5분봉이 없으면 NaN (판정 보류).
그래서 **5분봉은 이제 흐름 5의 입력이다.** `11`이 5분봉 파일이 있는 종목만 이어 붙이고, 없는 종목은 `no_min5_file`로 기록한다.

## 확정된 수집 결정
| 항목 | 결정 |
|---|---|
| 일봉 | 5년치, 코스피+코스닥 전 종목. `ka10081`, 수정주가 `upd_stkpc_tp=1` |
| 5분봉 | 키움 `ka10080`이 주는 약 1년치만 (5년 불가 확인). **코스피만** 결정. 정규장 종가 소스가 되면서 **코스닥도 수집해야 한다** (미결) |
| 거래소 | 접두어 없이 요청 = KRX 기준 (2026-12-04 삼성전자 거래량 26,210,588주가 KRX 화면과 일치) |
| 수정주가 | 기본 로직 유지 (삼성전자 2018-05-04 분할 전후 종가 비 1.02로 연속 확인) |
| 지수 가격 스케일 | **100배 정수.** 2026-12-04 KOSPI 종가 5,241.55 = 저장값 524155 |

## 적재 스키마
- 5분봉 키: `(code, venue_code, bar_start)`. `bar_end = bar_start + 5분`. `venue_code='KRX'`
- `session_code`: `opening_auction`, `continuous`, `closing_auction`, `post_close_gap`, `post_close`, `after_market`, `post_single_price`, `other`
- `price_basis='adjusted'`
- 거래대금은 키움 분봉에 없으므로 **종가×거래량 추정치**를 넣고 `turnover_method='estimated'`
- `source='kiwoom'`, `observed_at` 기록

## 업종 코드
- 코스피 (`mrkt_tp=0`): 001 종합, 002~004 규모별, 005~030 업종. 603~605는 변동성·배당 지수
- 코스닥 (`mrkt_tp=1`): 101 종합, 103~129 업종. 138~165는 지수 항목
- **코스피 029와 코스닥 129는 둘 다 "IT 서비스"지만 다른 지수다.** 코드로 구분한다
- 종목→섹터 매핑(`ka10099`의 `upName`, `upSizeName`)은 **현재 기준 분류**다. 과거 분류 변화는 반영되지 않는다

## 데이터 현황
| | 건수 |
|---|---:|
| `daily_prices` | 4,235,725행 (4,326종목) |
| `index_daily` | 91,838행 (지수 47개) |
| `min5_bars` | 33,156,281행 (2,483종목, 약 1년) |

`market.duckdb`는 **DuckDB 1.6 개발 빌드**로 만들어졌다. 안정 1.5.x에서 열리지 않으면 같은 내용의 parquet을 쓴다.

## 미해결
- **5분봉에 코스닥 4종목(028300, 196170, 247540, 263750)과 ETF·ETN이 섞여 있다.** "코스피만" 결정과 다르다. 필터 기준 미정
- 5분봉 시각 라벨이 봉 시작인지 종료인지 미확정 (현재 증거는 시작 시각에 더 맞음)
- 15:35 라벨 봉의 거래 성격 미확인
- 9월 14일 이전 16~18시 시간외단일가 봉이 없는 이유
- 일봉 거래량과 5분봉 합계 차이 약 0.6% (약 15만 주)
- 폐지 종목이 `ka10099`에 포함되는지 최종 확인 (`KIWOOM_CHECK_CODES`)
- 지수 `trde_qty`(천 주 추정), `trde_prica`(백만 원 추정) 단위 대조
- 코스닥 지수(101) 일봉 종가가 정규장 기준인지 미확인 (코스피 001은 정규장 확인). ETF 대용 검정은 코스피에서도 틀린 답을 내서 쓸 수 없다

## DuckDB 위치

`market.duckdb` 는 **전달하지 않는다** (3.1GB, 읽는 코드 없음). 일봉 갱신·클린 생성은
parquet만 읽고 쓴다 (`AIR_DATA_ROOT`).

`05_kiwoom_history_duckdb.py`(최초 대량 수집)와 `06_check_min5.py`(점검)만 DuckDB를 쓴다.
위치는 `AIR_DUCKDB_ROOT` 가 정하고, 설정하지 않으면 `shared/data/duckdb/` 를 본다.
`06` 은 파일이 없으면 안내하며 멈추고, `05` 는 없으면 새로 만든다.
