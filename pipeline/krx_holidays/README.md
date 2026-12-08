# 국내 증시 휴장일 달력 (2026-12-08)

앱이 "평일 = 거래일" 로 근사하던 것을 실제 휴장일로 바꾸기 위한 달력이다.
가져오기 → 적재 → 가공을 `build_krx_holidays.py` 하나가 한다.

## 원천과 규칙

| 원천 | 쓰는 곳 | 비고 |
|---|---|---|
| 지수 일봉 `analysis-data/parquet/prices/index_daily/001·101.parquet` | **과거의 정본.** 행이 없는 평일 = 휴장 | data_analysis `TradingCalendar` 와 같은 정의 (두 시장 중 하나라도 열리면 거래일) |
| `holidays` 패키지 (KR, 우주항공청 월력요항 기반) | 관측 이후 날짜 | 대체·임시공휴일·선거일 포함, 한국어 이름 |
| 거래소 규정 | 관측 이후 날짜 | 5월 1일(근로자의날·노동절) 휴장, **그해 마지막 평일 연말 휴장** (12-31 이 주말이면 그 전 평일: 2022-12-30, 2023-12-29) |
| `exchange_calendars` XKRX | 대조만 | 결과에 쓰지 않는다 |

**휴장 = 평일 ∩ (관공서 공휴일 ∪ 5/1 ∪ 그해 마지막 평일).**
2018-04-02 ~ 2026-12-04 지수 일봉의 휴장 평일 136일과 **한 날도 어긋나지 않는다** (`evidence/calendar/krx_holidays_check.json`).
규칙이 관측과 어긋나면 스크립트가 파일을 쓰지 않고 멈춘다.

참고 달력과의 차이 (2026-12-08):
- `exchange_calendars` 4.13.4 는 **2026-07-17 제헌절**(실제 휴장, 지수 일봉에 없음)과 2027-07-19 제헌절 대체휴일을 모른다. 그래서 참고로만 쓴다.

## 상태

| status | 기간 | 뜻 |
|---|---|---|
| `observed` | ~ 2026-12-04 | 지수 일봉 실측 (136일) |
| `scheduled` | ~ 2026-12-31 (`covered_through`) | 법정 공휴일·연말 휴장. 12-25, 12-31 |
| `provisional` | 2027 | 거래소가 2027 휴장일을 공고하기 전 추정 (16일). 노동절 대체(5-03)·제헌절 대체(7-19)는 월력요항 기준이고 거래소 공고로 확인해야 한다 |

## 출력

| 파일 | 내용 |
|---|---|
| `analysis-data/parquet/calendar/krx_holidays.parquet` | date, name, status, basis, weekday (154행) |
| `analysis-data/evidence/calendar/krx_holidays_check.json` | 규칙 대 관측 대조, 참고 달력 차이, 건수 |
| `app/data/krx_holidays.json` | 앱이 읽는 달력. **data_analysis `shared/universe/holidays.json` 과 같은 형식**(`holidays`·`covered_through`)에 `provisional`·`names`·`holidays_from`·`observed_through` 를 더했다. 그쪽 `TradingCalendar` 에 그대로 넣어도 된다 (모르는 키는 무시) |

## 다시 돌릴 때

- **매년 12월** 거래소가 다음 해 휴장일을 공고한 뒤 (`--covered-through` 를 다음 해 12-31 로)
- **임시공휴일이 지정됐을 때.** `holidays` 패키지가 반영하기 전이면 `--extra 2027-03-03=임시공휴일` 로 넣는다
- 지수 일봉을 갱신한 뒤 (관측 구간이 늘어난다)

```powershell
cd <TDK 저장소>
pip install -r pipeline\krx_holidays\requirements.txt
$env:AIR_DATA_ROOT = "C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)\analysis-data\parquet\prices"
python pipeline\krx_holidays\build_krx_holidays.py `
  --out-root "C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)\analysis-data" `
  --holidays-json app\data\krx_holidays.json
pytest -q
```

## 앱에서

`app/market_calendar.py` 가 읽는다 (표준 라이브러리만). `is_trading_day`, `prev_trading_day`, `holiday_name`, `coverage`.
달력이 덮지 못하는 날(2018-04 이전, 2028 이후)이나 파일이 없으면 예전처럼 평일 = 거래일로 근사하고 경고를 남긴다.

바뀐 곳: `clock.move_day`(등락률이 가리키는 거래일 → "어제 / 지난 수요일"), `structured/slots.kr_session_at`·`previous_kr_close`(아침 브리핑 공시 창),
`structured/facts._kr_label`·`_kr_day`, `analysis/team_anomaly.kr_session_open`(장중 폴링·자체 판정), `analysis/cause.window`(공시가 움직임보다 먼저인가),
`services/market.disclosures`(직전 거래일까지 공시 조회).
미국 공휴일은 아직 보지 않는다 (`slots.us_session_at`·`previous_us_session_date`).
