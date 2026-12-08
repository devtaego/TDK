# 환율·국고채 일별 (ECOS) — 2026-12-08

앱이 원·달러 환율을 FRED `DEXKOUS`(주 1회 공표, 며칠 늦음)로 받던 것을 한국은행 ECOS 일별 값으로 바꾸기 위한 수집기다.
국고채 3년·10년도 같이 받는다.

| series_id | ECOS 통계표·항목 | 단위 | 뜻 |
|---|---|---|---|
| `KR_USDKRW_CLOSE` | 731Y003 · 0000003 `원/달러(종가 15:30)` | 원 | 서울 외환시장 15:30 종가 (코스피 마감과 같은 시각) |
| `KR_KTB_3Y` | 817Y002 · 010200000 `국고채(3년)` | 연% | 시장금리(일별) |
| `KR_KTB_10Y` | 817Y002 · 010210000 `국고채(10년)` | 연% | 시장금리(일별) |

매매기준율(731Y001)은 받지 않는다 — 그날 아침 고시값이라 '오늘' 값처럼 보여 브리핑의 '직전 거래일 종가' 와 헷갈린다.

## 어떻게 만들었나

- **data_analysis 수집기를 그대로 쓴다.** `ecos_client.py`·`collect_indicators.py`·`air_paths.py` 는
  data_analysis `shared/ecos/` (57ac8e5) 에서 복사했다 (고치지 않음). 키를 로그에 남기지 않는 전송, 메타데이터 계약(항목 이름·단위),
  DuckDB 판 관리(indicator_*), Supabase 적재 형식(`air.sync_ecos_observations`, 규칙 `ecos-observations-v1`)이 같다.
- **더한 것은 일별 '시장이 열린 날' 검증 하나** (`collect_market_rates.py`). 원래 수집기는 일별 계열에 달력의 모든 날을 기대해서
  (기준금리처럼) 영업일에만 값이 있는 환율·금리는 실패한다.
  - 주말 값 → 실패 / 거래일(`app/data/krx_holidays.json`) 값 누락 → 실패, 단 마지막 거래일 하루는 공표 지연으로 허용
  - 거래소 휴장일 값 → 허용하고 `values_on_krx_holidays` 에 기록
  - 값 범위·하루 변화 한도 (`market-rates-registry.json` 의 `sanity`) → 단위·자릿수 오류를 잡는다
- 정의 형식은 data_analysis `series-registry.json` 과 같다. 운영 `air.economic_series.definition` 에 그대로 올라가므로
  **한 번 올린 정의는 바꾸지 않는다** (바꾸려면 새 series_id).

### 5년 수집 결과 (PC, 2026-12-08, run `62cf506b`)

2021-12-06 ~ 2026-12-07, 거래일 1,224일. 3계열 모두 거래일 누락 0, 검증 통과 (`status = succeeded`).

| 계열 | 행 | 거래소 휴장일 값 | 하루 최대 변화 |
|---|---:|---|---|
| 원/달러 종가 15:30 | 1,230 | 6일 — 2026-07-17 이후 공휴일만 (제헌절·광복절 대체·추석 2일·개천절 대체·한글날) | -4.29% (2022-11-11, 1,377.5 → 1,318.4) |
| 국고채 3년 | 1,229 | 5일 — 해마다 연말 휴장일 | +0.349%p (2022-09-26) |
| 국고채 10년 | 1,229 | 5일 — 해마다 연말 휴장일 | +0.321%p (2023-10-04) |

- **환율의 공휴일 값은 실제 거래다.** 2026-07-06부터 원/달러 외환시장이 24시간(주말·1월 1일 제외) 열려 평일 공휴일에도 거래한다
  (서울외환시장운영협의회 행동규범 개정, 2026-05-29 의결). 그 전 공휴일에는 값이 없다
- 국고채는 연말 휴장일(증시만 쉬는 날)에도 최종호가수익률이 있다
- 하루 변화 한도(환율 5%, 금리 0.5%p)는 실제 최대치보다 넉넉하다

## 운영 적재 순서

1. **마이그레이션 24** (`24_market_data_types.sql`): `air.event_types` 에 `MARKET_DATA.FX_RATE`·`MARKET_DATA.INTEREST_RATE` 추가.
   `economic_series.type_code` 가 이 표를 참조해서 없으면 적재가 실패한다
2. **PC 에서 수집** (아래). `runs\<run_id>\service.sql` 이 생긴다 (최근 1년, `air.sync_ecos_observations` 호출)
3. **service.sql 적용** → `air.economic_observations` 에 3계열 1년치. 같은 run 을 다시 적용하면 `already_applied`

## PC 에서 실행 (PowerShell)

저장소는 다른 작업 폴더와 섞이지 않게 따로 받는다.

```powershell
$repo = "$HOME\Documents\TDK-briefing-holiday"
if (Test-Path $repo) { git -C $repo pull } else { git clone -b briefing-holiday https://github.com/devtaego/TDK.git $repo }
cd $repo
python -m pip install -r pipeline\ecos_market\requirements.txt

$air = "C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)"
$env:AIR_DUCKDB_ROOT = "$HOME\Documents\TDK-work\duckdb"   # 판 관리 DuckDB. 공유 폴더 밖에 둔다 (.wal 문제)
python pipeline\ecos_market\collect_market_rates.py --output "$air\analysis-data\parquet\ecos\market-rates"
```

- 키는 기본으로 `C:\Users\<사용자>\Documents\ChatGPT\2차 프로젝트(air)\dev-handoff\shared\ecos\.env` 의 `ECOS_API_KEY` 를 읽는다
  (data_analysis ECOS 수집기와 같은 파일). 다른 곳이면 `$env:AIR_ECOS_ENV = "<.env 경로>"` 또는 `--env`.
  파일에 키가 없으면 환경변수 `ECOS_API_KEY` 를 보고, 그것도 없으면 바로 멈춘다. 수집기는 키를 화면·파일에 남기지 않는다.
- 기본 범위: 2021-12-06 ~ 어제 (다른 ECOS 계열·DART 목록과 같은 5년). 3계열 × 약 1,230행
- 끝나면 마지막 줄에 run 폴더 경로가 나온다. `manifest.json` 의 `status` 가 `succeeded` 여야 한다

## 앱에서

`app/clients/air_db.market_rates` → `services/market.kr_market_rates`(30분 재사용).
- `market.fx()` 는 ECOS 종가가 있으면 그것, 없으면 예전처럼 FRED
- 구조화 브리핑(아침·취침 전·주말) '시장 전체' 에 원·달러 종가와 국고채 3년·10년(전일 대비 bp). ECOS 값이 있으면 FRED 원·달러는 쓰지 않는다.
  직전 거래일 값이 아직 없으면 그 전 거래일 값까지는 날짜를 붙여 쓰고, 그보다 오래되면 넣지 않고 missing 으로
- 대화 "환율 얼마야" → "어제 기준 1달러에 1,314.4원이고 …" (값의 날짜를 말한다)
