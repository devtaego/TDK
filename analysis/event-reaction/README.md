# analysis/event-reaction — 발표일 시장 반응과 사건 중요도

발표일 주변의 지수 반응을 측정해 사건 유형별 중요도를 만든다. **현재 지수 단위 반응까지 끝났고, 0~100 점수 발행은 안 했다.**


> **2026-12-08 결정 — 반응성으로 별점을 매기지 않는다 (공시·거시 공통).** 배율을 별 1~3 으로 접으면 측정이 거의 같아도
> 계산 방식만 바뀌면 경계(1.2·1.5배)를 넘나들며 별이 바뀐다. 반응 크기는 배율·95% 구간·표본 수로만 싣는다.
> - 거시: `publish_sector_impact.py` 가 `reaction-profile-v1` 을 발행한다. `importance_score` 는 비우고(NULL), 배율은 `relative_reaction`,
>   달력 별점은 `calendar_stars`·`calendar_is_proxy` 열에 따로 싣는다. 종목 영향(`instrument_impact.sql`)은 점수 없이 업종 프로필을 가리킨다.
> - 공시: `analyze_disclosure_sector.py`·`build_disclosure_precedents.py`·`load_disclosure_reaction.py` 에서 별점 열을 뺐다 (배수·구간·표본 수).
> - 스키마: `db/migrations/23_drop_reaction_stars.sql`, `22_disclosure_reaction.sql`(다시 씀). **운영 DB 미적용.**
> - 예전 별점 코드(`publish_importance.py`, `combine_importance.py`)와 테스트는 `_retired/` 로 옮겼다.
> - 아래 "두 별점의 결합", "발행 완료", "종목까지 내려가는 사슬" 절의 별점 숫자는 **그때 기록**이다.

## 버전 흐름
| 버전 | 범위 | 스크립트 |
|---|---|---|
| v1 (pilot) | CPI, GDP 속보, 월간 수출입 최초, 기준금리 — 시장지수 2개 | `analyze_daily.py` → `verify_outputs.py` |
| v2 (full-ecos) | 전체 ECOS 발표 562개, 중복 판정 포함 | `analyze_all_ecos.py` → `verify_full_ecos.py` |
| v3 (sectors) | 업종·그룹 지수 45개 추가 (총 47개) | `analyze_sectors.py` → `verify_sectors.py` |
| v4 (market-adjusted) | 시장조정 AR/CAR 추가 | `analyze_market_adjusted.py` → `verify_market_adjusted.py` |
| 적재 | Supabase 발행 | `prepare_storage.py` → `verify_storage.py` → `load_storage.py` (운영 DB 적재·서버 검증, `AIR_REACTION_DATABASE_URL`) → `complete_storage.py` |
| 중요도 발행 | 업종 반응 → 업종 중요도 | `publish_sector_impact.py` (배율·표본·상태 + 달력 별점 따로 → `event_sector_impact_profiles`, `reaction-profile-v1`. 2026-12-07 까지는 결합 별점 `combined-stars-v1`) |

```powershell
python analyze_daily.py && python verify_outputs.py
python analyze_all_ecos.py && python verify_full_ecos.py
python analyze_sectors.py && python verify_sectors.py
python analyze_market_adjusted.py && python verify_market_adjusted.py
python -m unittest discover -p 'test_*.py' -v
```
필요 패키지: `numpy`, `pandas`, `duckdb`. 입력 경로·비교일 규칙·분석 기간은 `config.json`에 있다.

**입력·결과 폴더는 `AIR_REACTION_ROOT`** (= `analysis-data/parquet/reaction/data`)다. 이 폴더 안의 `pilot-v1`, `full-ecos-v2`,
`sectors-v3`, `market-adjusted-v4`, `threshold-check`, `storage` 를 읽고 쓴다. 저장소 안 `data/` 는 더 이상 보지 않는다
(설정하지 않으면 멈춘다. 위치 해석은 `reaction_paths.py`). 재분석한 뒤에는 `shared/ecos/apply_calendar_importance.py --data-root <analysis-data>`
로 별점 열(`importance_*`)을 다시 넣는다.
**로컬 입력만 읽는다.** 네트워크·키움 인증·운영 DB 적재가 필요하지 않다 (업종명 메타데이터만 공식 API에서 조회).
원본 DuckDB는 다른 프로세스가 쓸 수 있어 열지 않고 **Parquet만 읽는다.**

## 측정 방법
**시장조정 모형**
```
업종 일별 수익률 = α + β × 소속 시장 일별 수익률 + 잔차
```
- 공식 `ka10101` 시장구분으로 코스피 업종은 001, 코스닥 업종은 101에 연결한다. 시장 수익률을 1대1로 빼지 않는다
- 발표 거래일 T에서 **T−21까지** 끝나는 과거 최대 252거래일로 OLS 추정. 최소 120개 필요
- 추정 구간은 발표 전 20거래일을 비운다. 발표 당일 이후 자료는 적합에 쓰지 않는다
- 1일 = AR, 2일 = 시작일 계수를 고정한 CAR
- **각 비교일도 그 비교일 자신의 사전 자료로 별도 추정한다.** 발표 시점 모형을 과거 비교일에 소급 적용하지 않는다

**반응 배율**
```
배율 = |발표 구간 AR 또는 CAR| ÷ 비교 구간 |AR 또는 CAR| 중앙값
```
- 유효 비교일 20개 미만이거나 기준 잔차가 0이면 **보류**
- 비교일은 발표 전 자료만 쓴다. 같은 시작 요일, 같은 달력 간격, 유사한 직전 변동성, 알려진 발표일 회피
- 95% 구간은 연속 3개 발표일 블록 부트스트랩 4,000회. 10개 미만은 보류

## 섹터 구성 종목 공시 반영 (2026-12-07, 잠정)

거시 발표 겹침만 빼던 섹터 반응에, **섹터 구성 종목의 주가영향 공시**를 겹침으로 더했다.
구현은 `sector_disclosure.py`, 연결은 `analyze_sectors.py`, 측정은 `analyze_all_ecos.measure_all(disclosure_flags=...)`.

### 시가총액은 로컬에 없다 (업데이트 필요)

- `stock_list_full_kiwoom.csv`에는 `lastPrice`, `listCount`가 **현재 시점 값**으로만 있다. `현재 시가총액 = lastPrice × listCount`는 오늘 값이다.
- `hist_daily/*.parquet`에는 과거 상장주식수, 시가총액이 없다. 증자·감자·분할 이력도 로컬에 없다.
- 그래서 **과거 가중치는 시가총액 대신 사전 60거래일 평균 거래대금**(`amount_mil`)을 쓴다. d일의 가중치는 d-1일까지 자료로만 계산해 미래 정보가 섞이지 않는다 (최소 20일).
- 현재 시가총액은 **민감도 분석용**으로만 쓴다. 본 계산에 넣지 않는다.
- 시가총액 이력을 얻으려면 과거 상장주식수 이력(증자·감자·분할 공시 기반)을 만들어야 한다. 아직 없다.

### 겹침 규칙

| 항목 | 규칙 |
|---|---|
| 구성 | 현재 업종 분류 (`ka10099` upName, 시장은 marketCode로 구분). 과거 편입·편출 이력은 없다 |
| 공시 원천 | `dart_all.duckdb` `dart_list` (`stock_code`, `rcept_dt`, `report_nm`). 시각이 없어 전부 **가능한 겹침**으로 둔다 |
| 포함 유형 | 공급계약, 증자결정, 감자결정, 배당결정, 자기주식 취득·처분·신탁, 영업(잠정)실적, 결산실적공시예고. 영업실적은 '전망'을 뺀다 |
| 제외 | 정정 공시(`정정` 포함), 주주명부폐쇄·기준일 설정 |
| 휴장일 | 다음 거래일로 옮긴다 (보수적) |
| 노출도 | `Σ(공시 낸 구성종목 가중치) ÷ Σ(구성종목 가중치)`, 날짜별 |
| 겹침일 | 노출도 **≥ 0.20** (2026-12-07 확정. 50% 이상은 분산이 약 2배로 날짜 묶음 부트스트랩에서 유의. 20–30%는 다음날 분산만 1.36배로 유의, 근거가 약함) **또는 노출도를 계산하지 못한 날** |
| 가중치 없는 날 | 대부분 종목의 가격 이력이 **2021-12-06부터**라서 2018~2021-11(926거래일)은 가중치가 없다. 이 날은 공시 없음으로 보지 않고 **안전하지 않은 날**로 세서 새 코호트에서 빠진다. 해결은 과거 가격 이력 보강. **현재 유효 기간: 2022-01 이후 사건** (가중치는 최소 20거래일 이력이 쌓이면 계산되고, 이후 60거래일 평균) |
| 사건 판정 | 사건 구간 `[i, i+h-1]`에 겹침일이 하나라도 있으면 공시 겹침 |
| 대조군 | **노출도 ≥ 임계값인 날만** 대조군 후보에서 뺀다. 노출도를 못 구한 날은 대조군을 건드리지 않는다 (기존 코호트 결과 유지, 대신 그 날 대조군의 공시는 확인하지 않는다) |

### 새 코호트 — 최종 결과 묶음 (2026-12-07 확정)

- `without_macro_and_disclosure_in_window`: 거시 겹침**과** 공시 겹침이 모두 없는 사건. **최종 결과 묶음이다** → [공시반영_임계치_분석_2026-12-07.md](공시반영_임계치_분석_2026-12-07.md) 2절.
- 기존 `without_other_ecos_in_window`는 지우지 않고 비교용으로 남긴다. 결과표 4곳(`analyze_all_ecos` 2곳, `analyze_sectors`, `analyze_market_adjusted`)과 종목 중요도 질의(`db/queries/instrument_impact.sql`), 별점 발행(`publish_importance.py --cohort`)은 새 코호트를 쓴다.
- `prepare_storage.py` 는 코호트 4종을 모두 발행한다 (프로필 26,496, 서비스 8,832). 운영 DB 의 코호트 제약은 `db/migrations/19_cohort_disclosure.sql` 로 4종까지 넓혔다 (2026-12-07 적용). 12-07 재분석본은 `load_storage.py` 로 적재·검증했다 (2026-12-07). 결합 별점은 `publish_sector_impact.py` 로 발행했다 (2026-12-07 19:11, 발행 실행 `701f871d…`, 4,320행, 검증 4,320행 일치). 12-06 발행분(`f1c59040…`, 3,240행)은 기록으로 남는다. 발행할 때 이미 계산된 사건의 종목 영향(`event_instrument_impacts`)도 `db/queries/instrument_impact.sql` 을 그대로 실행해 갱신한다 (점수·근거·프로필이 바뀐 행만, 2026-12-07 추가).
- 시장지수(001·101)는 공시 플래그를 넣지 않으므로 새 코호트가 기존 단독 코호트와 같다.

### 실행

```
set AIR_PRICE_ROOT=<받은 위치>\analysis-data\parquet\prices
set AIR_DUCKDB_ROOT=<받은 위치>\analysis-data\duckdb
set AIR_REACTION_ROOT=<받은 위치>\analysis-data\parquet\reaction\data
python analyze_sectors.py && python verify_sectors.py
python -m unittest test_sector_disclosure test_disclosure_measure -v
```

`manifest.json`에 `disclosure_overlap`(규칙·임계값·사용 행 수)과 `disclosure_stats`(섹터별 구성 종목 수, 가중치 있는 종목 수, 노출도 결측일, 겹침일 비율)가 남는다. **겹침일 비율이 이상하게 높은 섹터는 결과를 쓰기 전에 확인한다.**

### 확인한 것과 못 한 것

- 단위 테스트 16개 통과 (규칙 분류, 휴장일 이동, 과거 자료만 쓰는 가중치, 노출도 계산, 임계값, 사건 구간 겹침, 대조군 제외, 새 코호트).
- 기존 테스트 91개 중 10개는 `AIR_DATA_ROOT`·`AIR_EVIDENCE_ROOT` 미설정으로 실패한다. 변경 전에도 같은 10개가 실패했다. PC 환경에서 확인해야 한다.
- **전체 실행 완료** (2026-12-07 15:13 KST 산출물, 임계값 0.20 확정). 결과는 `analysis-data/parquet/reaction/data` 에 있다. 운영 DB 에는 아직 올리지 않았다.
- 공시 시각은 아래 "공시 반영 시점" 절을 본다 (2026-12-07 부터 DART 웹 게시 시각, 접수번호로 연결).

## 결과 (요약)
로컬 (12-07 재분석): 지수 47, 발표 563, 관측 122,544, 프로필 26,496 (코호트 4종), 시장모형 95,805
Supabase: 12-07 재분석본 적재·검증 완료 (2026-12-07 18:20, 코호트 4종, 프로필 8,832 / 관측 22,816, 실행 `dac02d79…`·`fdcd2043…`·`1e04d2e1…`). 12-06 분석본(코호트 3종, 프로필 6,624)도 남아 있고, 조회 뷰는 최신 실행을 쓴다

테스트 30개, 시장조정 독립 검산 14항목 통과. SQL 회귀로 전체 α·β를 재추정해 대조했다.

## 해석의 한계 (보고서에 반드시 함께 쓴다)
- 업종 추가 반응은 **선택한 단일 시장모형의 잔차**다. 거시 발표의 인과효과가 아니다
- 시장지수에 해당 업종이 포함된다. 비중이 큰 업종은 공통 반응이 함께 제거될 수 있으므로 **자체 반응을 반드시 같이 본다**
- 일봉이라 장중 발표 전 움직임, 전날 밤 미국 뉴스, 기업 뉴스가 섞인다. 단독일도 "다른 뉴스가 없는 날"이 아니다
- 252일 고정 베타는 국면 변화에 늦다. 20일 공백·120개 최소 표본은 파일럿 규칙이며 최적값으로 검증한 것이 아니다
- 같은 발표일에 여러 업종이 움직였다고 표본 수가 늘어난 것으로 세지 않는다
- 업종명은 `ka10101` 현재 명칭이다. **과거 분류·편입 이력을 복원한 것이 아니다**
- 5개 지수는 2024-12-09부터만 자료가 있다. 관측 이전을 채우지 않는다
- 종목 4,223개를 임의로 묶어 공식 업종지수로 취급하지 않는다
- 날짜만 확인된 발표는 후보별 잔차를 따로 저장하고 점추정에 넣지 않는다
- **별점은 산출·적재했다** (2026-12-06, 운영 DB 1,402행: ★3 104 / ★2 476 / ★1 822, 보류 5,222). 다중검정 보정은 아직 하지 않았고 임계값은 잠정이다

## 발표 중복
네 지표(CPI·GDP속보·수출입·금리) 사이의 중복만 확인했다.
- 1거래일: 발표 179회가 170거래일에 연결. CPI와 수출입이 9거래일에 함께 걸린다
- 2거래일: **수출입 59회 중 47회**의 구간에 다른 대상 발표가 들어간다. CPI 9회, 금리 1회. GDP 속보는 중복 없음
- **전체 배율을 지표 고유 영향도로 쓰면 안 된다.** `without_other_priority_in_window` 결과를 따로 확인한다
- 다른 국내 지표와 주요 미국 발표까지 중복 캘린더를 확장해야 한다. 같은 날짜뿐 아니라 **직전 국내 종가부터 분석 종료 종가까지의 구간**으로 중복을 판단한다

## family → `type_code` 매핑 — **확정** (2026-12-06, A안)

두 계층의 키가 다르다. 반응 분석(`air.index_reaction_profiles`)은 **family**로, 서비스
테이블(`air.event_sector_impact_profiles`)은 **`type_code`**로 키를 잡는다.
family 12종이 `type_code` 7종으로 접히므로 그냥 바꿔 넣으면 **CPI 반응과 PPI 반응이 한 칸에 섞인다.**

**그래서 별점의 키는 family 로 두고, 서비스에 올릴 때 family 를 `variant_key` 에 담는다.**
`variant_key` 는 유니크 키에 들어 있어 family 가 다르면 별개 행이 된다.

| 파일 | 역할 |
|---|---|
| `family_type_map.json` | 매핑 12종 + 충돌·horizon·estimate_status 변환 규칙 |
| `family_map.py` | 매핑을 읽는다. **모르는 family 가 오면 추측하지 않고 멈춘다** |
| `verify_family_map.py` | DB 상태와 대조. 네트워크 없이도 커밋된 스냅샷으로 돈다 |
| `family_map_db_snapshot.json` | 2026-12-06 DB 조회값 |
| `../../db/queries/verify_family_map.sql` | 스냅샷을 다시 뽑는 쿼리 |

다대일로 접히는 곳은 셋이다.

| `type_code` | 접히는 family |
|---|---|
| `MACRO_RELEASE.INFLATION` | CPI, PPI |
| `MACRO_RELEASE.GROWTH` | GDP, GNI, NATIONAL_ACCOUNTS |
| `MACRO_RELEASE.PRODUCTION_TRADE` | TRADE, TRADE_FINAL, INDUSTRY |

`RATE` 는 거시 발표가 아니라 `MONETARY_POLICY.RATE_DECISION` 으로 간다.
`MACRO_RELEASE.CONSUMPTION`·`INVENTORIES`·`MONEY_SUPPLY` 는 매핑하지 않았다 — ECOS 계열은
있으나 원문 발표 문서로 잡히지 않아 연결할 근거가 없다.

`variant_key` 는 `<FAMILY>|<cohort>` 형식이다. family 만으로는 부족하다 — 반응 분석이
cohort 4종(`all_exact_clock`, `with_other_ecos_in_window`, `without_other_ecos_in_window`, `without_macro_and_disclosure_in_window`)으로
나뉘어 있어 함께 담아야 행이 겹치지 않는다. `split` 은 현재 `pooled` 하나뿐이라 넣지 않았다.

### 두 계층의 컬럼 차이 — 처리 방법

| 문제 | 조치 |
|---|---|
| ~~`horizon_days=2` 를 받을 값이 없다~~ | **해결.** 마이그레이션 14 로 `'2d'` 를 CHECK 에 추가했다. `1d`=AR(1거래일), `2d`=CAR(2거래일). 분석이 내는 두 구간을 모두 발행할 수 있다 |
| `estimate_status` 값이 다르다 | 분석 3종 → 서비스 3종(`ready`/`low_sample`/`research_prior`) 변환을 `estimate_status_for()` 에 넣었다. 별점이 보류면 `ready` 로 못 보낸다 (CHECK 가 `importance_score` NOT NULL 을 요구) |
| `importance_score` 가 0~100 CHECK | 별점 1~3 을 넣으면 통과하지만 눈금이 다르다. `impact_model_runs.method` 에 `stars-1-3` 이라고 적어 둔다 |

### 남은 전제 — 업종 엔티티

`sector_id` 는 `air.entities(entity_id, entity_kind)` 복합 외래키이고, `sector_kind` 는
**`'sector'` 로 고정된 생성 컬럼**이다. 그래서 `entity_kind='sector'` 인 엔티티만 참조할 수 있다 —
DB 가 발행인(issuer) 엔티티를 가리키는 것을 물리적으로 막는다. 업종 45개는 `entity_kind='sector'`, `namespace='KRX_SECTOR_INDEX'` 로 **적재 완료**다 (2026-12-06).

### 확인한 것

2026-12-06, 운영 DB에서 트랜잭션 안에 넣고 전부 롤백해 8개를 확인했다.

| 시험 | 결과 |
|---|---|
| 업종 엔티티 → `horizon='2d'` 프로필 삽입 | OK (마이그레이션 14 작동) |
| 같은 `type_code` + 다른 family → 별개 행 | **OK — CPI★3 과 PPI★2 가 안 섞인다** |
| 같은 family 의 `1d` 와 `2d` 공존 | OK |
| 같은 `(family, horizon)` 중복 | 차단 |
| 모르는 horizon (`4d`) | 차단 |
| 별점 보류를 `ready` 로 | 차단 → `low_sample` 로 내려야 한다 |
| 종목 영향 `horizon='2d'` (복합 외래키) | OK |

## 두 별점의 결합 — **평균** (2026-12-06 결정, **2026-12-08 폐기**: 반응성 별점을 쓰지 않는다. 기록으로 남긴다)

별점이 두 종류다. 다른 것을 재고 있다.

| | 키 | 성질 |
|---|---|---|
| 실증 `stars-v1` | family × 지수 | 측정된 반응 배율. **업종마다 다르다** |
| 달력 `calendar-importance-v1` | family | 발표 자체의 정적 우선순위. **family 하나에 값 하나** |

달력 별점은 `shared/ecos/apply_calendar_importance.py` 가 프로필 parquet에 컬럼으로 붙여 둔다
(`importance_stars`, `importance_basis`, `importance_is_proxy` 등). 행 단위 결합은 이미 돼 있다.

### 규칙

`combine_importance.py` 가 `combine(실증, 달력, 대용여부)` 로 계산한다.

| 상황 | 결과 | `combined_basis` | 서비스 `estimate_status` |
|---|---|---|---|
| 둘 다 있다 | **평균** (0.5 단위 그대로) | `blended` | `ready` |
| 실증 보류 | 달력 단독 | `calendar_only` | `research_prior` |
| 달력이 대용 | 실증 단독 (달력 제외) | `empirical_only` | `ready` |
| 대용 + 실증 보류 | **점수 없음 (NULL)** | `unscored` | `low_sample` |

- **반올림하지 않는다.** `importance_score` 가 numeric 이라 2.5 를 그대로 담는다.
- **대용은 평균에 넣지 않는다.** HOUSING 은 한국 원천이 없어 **미국 FHFA 주택가격지수**의 별 1개를
  빌려 왔고 (국가·기관·방법론이 다르다), GNI 는 GDP 별점을 차용했다. 다른 것을 재는 값이라 섞지 않는다.
- **점수 없음은 0 이 아니다.** NULL 이다.

### 실데이터 결과 (9,720행, 시장조정)

| 근거 | 행 | 비율 |
|---|---:|---:|
| `calendar_only` | 6,549 | **67%** |
| `unscored` | 1,589 | 16% |
| `blended` | 1,551 | 16% |
| `empirical_only` | 31 | 0.3% |

결합 별점 분포: 1.0 → 745 / 1.5 → 303 / 2.0 → 2,632 / 2.5 → 348 / 3.0 → 4,103 / 없음 → 1,589

family 별 (1거래일, 단독 구간 135행씩):

| family | 달력 | 대용 | 실증 별점 있는 행 | 결합 평균 |
|---|---:|---|---:|---:|
| RATE | 3 | | 45 | 2.73 |
| CPI | 3 | | 109 | 2.52 |
| LABOR | 3 | | 80 | 2.53 |
| GDP | 3 | | 39 | 2.79 |
| INDUSTRY | 3 | | 107 | 2.38 |
| NATIONAL_ACCOUNTS | 3 | | **0** | 3.00 (달력뿐) |
| TRADE | 2 | | 112 | 1.87 |
| TRADE_FINAL | 2 | | **0** | 2.00 (달력뿐) |
| BOP | 2 | | 111 | 1.80 |
| PPI | 1 | | 114 | 1.21 |
| GNI | 3 | 대용 | 0 | **없음** |
| HOUSING | 1 | 대용 | 0 | **없음** |

### 알아 둘 것 — 결합 결과의 67%는 달력뿐이다

실증 별점은 표본이 모이는 조합에만 있다. 그래서 전체의 **67%가 `calendar_only`** 로 나온다.
달력 별점은 family 하나에 값 하나이므로, 그 행들은 **47개 업종이 모두 같은 점수**를 갖는다.
즉 결합 점수만으로는 업종을 줄 세울 수 없다 — 업종 구분은 `blended` 16%에서만 생긴다.

평균을 쓰면 `blended` 행에서도 업종 간 간격이 절반으로 줄어든다. 실증이 3 과 1 로 갈린 두 업종이
평균 후 2.5 와 1.5 가 된다 (간격 2 → 1).

이것은 평균이라는 선택의 결과이고 버그가 아니다. 업종 줄 세우기가 더 중요해지면
실증에 가중치를 더 주거나, 달력을 상한·동점 가르기로만 쓰는 쪽을 검토한다.

`GNI`·`HOUSING` 두 family 는 중요도가 아예 없다. 달력이 대용이고 실증 표본이 0이다.

## 발행 완료 (2026-12-06, 결합 별점 — 2026-12-08 폐기된 방식의 기록)

> **2026-12-07: 이 수동 발행을 `publish_sector_impact.py` 로 자동화했다.** 계산은 운영 DB 안에서 SQL 한 번으로 하고
> (재료가 이미 DB 에 있다), 규칙은 `publish_importance`·`combine_importance`·`family_type_map.json`·달력 `mapping.json` 에서 가져온다.
> 같은 SQL 로 아래 12-06 발행분 3,240행을 다시 계산해 **모든 열이 일치**하고, 세 실행의 `stars` 도 일치함을 확인했다 (`--reproduce`).
> 발행 실행 ID 는 원본 실행에서 정해져(uuid5) 다시 돌려도 중복이 생기지 않는다. 12-07 재분석본(`1e04d2e1…`)을 원본으로 하면
> 발행 실행 `701f871d…` 에 4,320행(코호트 4종)이 들어간다. `instrument_impact.sql` 은 `published_at` 이 가장 늦은 발행 실행을 쓴다.

`air.event_sector_impact_profiles` 에 **3,240행**을 올렸다 (`impact_model_runs.model_version='combined-stars-v1'`).

| `estimate_status` | 행 | 점수 | 뜻 |
|---|---:|---|---|
| `ready` | 684 | 1.0~3.0 | 실증 + 달력의 평균 (`blended`) |
| `research_prior` | 2,047 | 1~3 | 실증 보류 → 달력 단독 (`calendar_only`) |
| `low_sample` | 509 | 없음 | 대용 달력 + 실증 보류 (`unscored`) |

**원본 분석 실행 셋 중 `daily-sector-market-model-v4`(시장조정) 하나만 발행했다.**
`daily-full-ecos-sector-v3`(시장조정 전)와 `daily-full-ecos-reaction-v2`(시장지수 전용)는
같은 `(업종, family, cohort, horizon)` 키를 또 만들어 유니크 제약과 충돌한다. 발행 실행을
구분하려면 `impact_model_runs` 를 나누거나 `variant_key` 에 원본 실행을 넣어야 한다.

시장지수(001·101) 144행은 **발행하지 않는다.** `sector_kind` 가 `'sector'` 로 고정된
생성 컬럼이라 시장 엔티티를 가리킬 수 없다.

### 대조 확인

발행값이 기존 분석과 맞는지 확인했다. 가장 강한 조합이 **증권(거래소) × `RATE|without_other_ecos_in_window`
1일, 표본 12건, 배율 2.83, 결합 별점 3.0** 으로 나왔다 — 시장조정 보고서의 2.83배와 일치한다.

## 종목까지 내려가는 사슬 — 완성 (2026-12-06)

```
event_versions.type_code + family ─┐
instrument_classifications (현재)  ─┼→ event_sector_impact_profiles
instruments                        ─┘        └→ event_instrument_impacts
```

질의: [`../../db/queries/instrument_impact.sql`](../../db/queries/instrument_impact.sql)

고정한 변형: `cohort='without_macro_and_disclosure_in_window'`(거시 + 섹터 공시 겹침 제외, 2026-12-07 전환. 그 전은 `without_other_ecos_in_window`), `horizon='1d'`,
`model_version='combined-stars-v1'`, `rule_version='sector-profile-v1'`.
단독 구간을 쓰는 이유는 전체 구간 배율을 지표 고유 영향도로 쓸 수 없기 때문이다.

### 시범 적재 — 예정 금통위 (2027-01-14)

2,680종목 전부 점수를 받았다 (`unscored` 0건).

| 결합 별점 | 종목 | 어디서 왔나 |
|---:|---:|---|
| 3.0 | 608 | 실증 ★3 + 달력 3 (286) / 실증 없음 → 달력 3 단독 (322) |
| 2.5 | 432 | 실증 ★2 + 달력 3 |
| 2.0 | 1,640 | 실증 ★1 + 달력 3 |

증권(거래소)은 표본 12·`ready`·3.0 으로 나왔다 — 배율 2.83 의 실측과 이어진다.

### **읽을 때 주의** — 같은 3.0 이 같은 근거가 아니다

| 업종 | 종목 | 별점 | 근거 |
|---|---:|---:|---|
| IT 서비스 (코스닥) | 233 | 3.0 | `research_prior`, **표본 0** — 달력 별점뿐 |
| 유통 (코스닥) | 102 | 3.0 | `ready`, 표본 15 |
| 증권 (거래소) | 29 | 3.0 | `ready`, 표본 12 |

**금통위에 반응한 측정 근거가 없는 233종목이, 근거가 있는 증권 29종목과 같은 최상위 등급을 받는다.**
평균 결합의 구조적 결과다 (달력 별점은 업종을 구분하지 않는다).
발송에서 `estimate_status` 를 함께 보지 않으면 근거 없는 알림이 상위를 채운다 →
[`../../docs/07-open-items.md`](../../docs/07-open-items.md) A11

## 중요도 발행까지 남은 일
현재는 **지수 반응**이고, 흐름 4가 필요한 것은 **종목 중요도**다. 사이에 두 단계가 비어 있다.

1. ~~지수 반응 → `(type_code, sector_id)` 매핑~~ **완료** (위 A안). 남은 것은 위 세 가지 컬럼 불일치
2. ~~섹터 점수 → 종목 점수~~ **완료.** `instrument_classifications` 2,680건 적재, `event_instrument_impacts` 8,040건 (위 '종목까지 내려가는 사슬' 참조)

발행은 `impact_model_runs`와 결과 행을 **같은 트랜잭션**에서 채운 뒤 `published_at`을 설정한다. 실시간 작업은 호환되는 발행 버전 하나를 고정하고, 점수를 찾지 못하면 `impact_basis='unscored'`, `impact_score=NULL`로 기록한다.

## 공시 반영 시점 (2026-12-07 추가)

- 기본은 **다음 거래일** 반영이다. 공시 시각이 있으면 예외를 둔다.
- 시각은 **DART 웹 게시 시각**이다 (`AIR_DUCKDB_ROOT/dart_web_time.duckdb` 의 `dart_web_time` 뷰). 공시마다 **접수번호로** 붙인다.
  웹으로 아직 못 받은 날짜는 KIND 분 단위 시각(시드, 2023-12 이후)이 들어 있다 → `shared/disclosure/README.md`
- 게시 시각이 **15:30 전**이면 게시일의 거래일(휴장일이면 다음 거래일), 15:30 이후면 다음 거래일 반영.
  전날 저녁 접수분은 다음 날 07:30 게시라 그날 반영된다.
- 시각이 없는 공시(2023-12 이전, 또는 시각을 못 붙인 공시)는 접수일 다음 거래일 반영.
- 2026-12-07 이전에는 KIND 시각을 **종목·날짜**로 맞추고 그날 가장 늦은 시각을 모든 공시에 썼다. 공시별 접수번호로 바꾼 뒤
  반영 거래일이 같은 공시 98.2% (2023-12 이후 97.2%, 그 전 100%). 달라진 것은 같은 날 장 마감 뒤 다른 공시가 있어 다음 날로
  밀렸던 장중 공시(→ 당일)와, 본 공시의 시각을 빌려 쓰던 부수 공시(매매거래정지 등 → 다음 날)다.
- 구현: `sector_disclosure.effective_trading_day`, `disclosing_matrix`, `analyze_sectors.load_disclosure_times`. 테스트 `test_effective_day.py`.
- **아래 점검 수치와 `analysis-data/parquet/reaction/data` 의 12-07 결과는 바꾸기 전(KIND 종목·날짜) 기준이다.** DART 웹 1년치를 넣은 뒤 다시 돌린다.
- 점검 스크립트 `threshold_variance_check.py`(결과는 `$AIR_REACTION_ROOT/threshold-check/`)는 새 반영 시점 기준으로 다시 돌렸다. 노출 0 구간 대비 분산 배율: 당일 기준 50% 이상 약 1.96배, 다음날 기준 20–30% 약 1.36배.
- 점검 결과 20–30% 구간의 신호는 당일이 아니라 다음날에 나타난다. 시각 정보를 넣어도 이 점은 남아 있으므로, 실제 반영 지연이 더 긴지는 검정으로 확인해야 한다.

### 후속 검토: 다음날 겹침 규칙

- 현재 규칙은 공시를 당일 또는 다음 거래일 하나로만 반영한다.
- 2026-12-07 부트스트랩에서 노출도 20–30% 구간의 분산은 다음날에만 기준보다 크다 (1.36배, 95% 구간 1.06–1.68). 당일에는 차이가 없다.
- 후속 검토: 다음날 신호를 반영해 그 다음 거래일도 겹침으로 볼지 정한다. 시차와 구간을 여러 번 본 뒤의 결과이므로 다중검정 보정 후에 결정한다. 아직 규칙을 바꾸지 않았다.

