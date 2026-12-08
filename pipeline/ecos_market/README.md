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

## 어디에 무엇을 두나

| 곳 | 기간 | 갱신 |
|---|---|---|
| analysis-data `parquet/ecos/market-rates/runs/62cf506b-…` | 5년 (2021-12-06 ~ 2026-12-07) | 처음 한 번. 분석·과거 확인용 |
| PC `Documents\TDK-work\duckdb\ecos_market.duckdb` | 5년 + 매일 쌓임 | 매일 (판 관리 indicator_*) |
| 운영 Supabase `air.economic_observations` | **최근 1년만** (계열당 약 245행) | 매일. 새 날이 들어가고 1년보다 오래된 날은 지워진다 |

5년 기준본을 다시 만들 때 (운영에는 올리지 않는다):

```powershell
cd "$HOME\Documents\TDK-briefing-holiday"
$env:AIR_DUCKDB_ROOT = "$HOME\Documents\TDK-work\duckdb"
python pipeline\ecos_market\collect_market_rates.py --output "C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)\analysis-data\parquet\ecos\market-rates"
```

지우는 것은 `air.sync_ecos_observations` 가 한다 — 배치의 서비스 창(어제 기준 1년) 밖에 있는 **그 계열의** 관측만 지운다.
그래서 매일 돌리면 새 날 하나가 들어가고 가장 오래된 날 하나가 빠진다. 같은 날을 다시 받으면 duplicate 로 넘어가고,
ECOS 가 과거 값을 고치면 새 판(content_hash)이 쌓인다.

## 매일 갱신 (Windows 예약 작업 `AIR-ECOS-Market`, 09:40·17:40 KST)

data_analysis 의 `AIR-BOK-Schedule`(flows/02-calendar-sync) 과 같은 방식이다.

- `register_daily.ps1`: Supabase 연결(Session pooler 호스트 + DB 비밀번호)을 받아 **한 번 실제로 받아 올려 보고**,
  성공하면 연결 문자열을 DPAPI(이 Windows 계정만 풀 수 있음)로 `%LOCALAPPDATA%\AIR\EcosMarket` 에 저장하고 작업을 등록한다
- `run_daily.ps1`: 작업이 부른다. `collect_market_rates.py --daily --publish`. 로그는 `Documents\TDK-work\ecos_market\daily-run.log`
- `--daily`: 최근 1년만 받는다 (계열마다 요청 1번). `--publish`: 운영에 올린다.
  올리기 전에 마이그레이션 24(`MARKET_DATA` 사건 유형 2개)를 넣는다 — 이미 있으면 아무것도 하지 않는다
- 09:40 에 어제 종가가 아직 ECOS 에 없으면 마지막 날 누락으로 허용하고, 17:40 이나 다음 날 실행이 채운다

```powershell
cd "$HOME\Documents\TDK-briefing-holiday"
git pull
powershell -ExecutionPolicy Bypass -File pipeline\ecos_market\register_daily.ps1
```

DB 비밀번호는 12-08 대화에 노출돼 교체가 필요하다. **교체한 뒤 등록**하고, 나중에 다시 바꾸면 `register_daily.ps1` 을 다시 돌린다.

## 앱에서

`app/clients/air_db.market_rates` → `services/market.kr_market_rates`(30분 재사용).
- `market.fx()` 는 ECOS 종가가 있으면 그것, 없으면 예전처럼 FRED
- 구조화 브리핑(아침·취침 전·주말) '시장 전체' 에 원·달러 종가와 국고채 3년·10년(전일 대비 bp). ECOS 값이 있으면 FRED 원·달러는 쓰지 않는다.
  직전 거래일 값이 아직 없으면 그 전 거래일 값까지는 날짜를 붙여 쓰고, 그보다 오래되면 넣지 않고 missing 으로
- 대화 "환율 얼마야" → "어제 기준 1달러에 1,314.4원이고 …" (값의 날짜를 말한다)
