# air-voice-integration × data_analysis 대조, 구조화 브리핑 (2026-12-07)

기준: `air-voice-integration` 4a6888e (12-07 19:10) / `data_analysis` 8f811ba (12-07 19:28).
원칙: **두 브랜치가 같은 것을 다르게 하고 있으면 data_analysis 최신판이 정본이 된다고 보고** 이 브랜치를 그쪽에 맞춘다.
이 서버는 Supabase 를 읽기만 한다 (air_db 의 원칙 유지).

---

## 1. 이 브랜치에 이미 있던 비슷한 기능 — 새로 만들지 않고 그대로 쓴 것

| 요청 항목 | 이미 있던 것 | 구조화 브리핑에서 |
|---|---|---|
| 슬롯별 브리핑 | `briefing.py` (morning·lunch·close·night·weekend, 항목 점수·최대 7개, 설명 방식 3단계) | 그대로 둠. 구조화 브리핑은 `/v1/briefing/structured` 로 따로 (앱 호환) |
| 시장 전체: 국내 지수 | `market.kr_indices` (키움 ka20001) | 그대로 |
| 시장 전체: 미국 | `market.overseas` (FRED 나스닥 + ETF) | 종가는 FRED 실지수 4개로, ETF 는 "추종 ETF" 로 표시 (아래 3번) |
| 환율 | `market.fx` (FRED DEXKOUS) | 관측일을 보고 4일 넘으면 버림 (주 1회 공표) |
| 국내 지표 | `market.macro` / `base_rate` (Supabase) | 그대로 |
| 종목 시세·잔고·평가손익 | `market.holdings/quote` (키움) | 그대로. 수량·평단이 있어 손익·비중도 넣는다 |
| 수급 | `analysis/flow.py` + 키움 ka10059 | 문장은 `flow_speech` 그대로 |
| 왜 움직였나 | `analysis/cause.py`, `insight.move_reason` | 원인 문장은 공시·뉴스·이상변동 사실을 cite 할 때만 (검증기가 강제) |
| 과거 비슷한 공시 반응 | `analysis/precedent.py` | 그대로 쓰되 반영일 규칙을 데이터팀과 같게 고침 (3번) |
| 일정 × 업종 반응 | `air_db.upcoming_events` + `analysis/event_impact.py` | 정렬 규칙을 데이터팀 확정안으로 고침 (3번) |
| 이상 변동 | `analysis/anomaly.py`(일봉), `services/realtime.py`(장중) | 데이터팀 판정을 우선하고 이것은 대체로 (3번) |
| 중복 제거 | `storage.already_delivered/mark_delivered` | 같은 키를 써서 두 브리핑이 서로 중복하지 않음 |
| 하루 LLM 상한 | `budget.take_llm` | 구조화 브리핑도 같은 상한을 씀 |

---

## 2. 이력 대조 — data_analysis 는 바뀌었는데 이 브랜치는 이전 판에 맞춰져 있던 곳

| # | 이 브랜치 (작성 시각) | data_analysis 최신 (시각) | 차이 | 조치 |
|---|---|---|---|---|
| **1** | `services/realtime.py` 장중 이상 변동: 20일 표준편차 2.5배 & 3% (`098e758`, 10:42~11:16) | 흐름 6 **v4b 운영 코드** (`0f21816` 15:33 → `a6ef167` 17:16 → `8f811ba` 19:28): 시가 갭 제외, 시장모형 β, 시간대 6구간 × 규모군 k, `air.anomaly_signals` 에 `signal_scope='intraday'` 로 기록. 마이그레이션 21 **운영 DB 적용 완료** | 판정 규칙·대상이 다르다. 같은 종목에 두 판정이 따로 울릴 수 있었다 | **흐름 6 기준이 있는 종목은 자체 판정을 끄고**, 팀 알림을 1분마다 읽어 그대로 내보낸다. 기준이 없는 종목(코스닥 등)만 자체 규칙 |
| **2** | `briefing.py`·`build_alerts` 일봉 이상 변동: 같은 20일 표준편차 규칙. `air_db.anomalies` 는 있었지만 **아무도 안 불렀고**, `stock_return`(log)·`z_score` 만 읽었다 (`bf925a1` 10:39, `6563ead` 15:28) | 흐름 5: **정규장 종가(15:30)** (`fc1a32c` 15:33), **시장모형 β** + k_on 3.5 (`a6ef167` 17:16, 마이그레이션 18 `beta` 컬럼), 코스닥 지수도 15:30 (`6792023` 17:38) | 키움 일봉 종가는 애프터마켓(20:00)까지 바뀌는 값이라 팀 기준과 다르다. log 수익률을 사람이 읽는 등락률로 쓸 뻔했다 | `air_db` 가 `raw_return`·`excess_return`·`beta`·`signal_scope`·`bar_time`·`threshold_on` 까지 읽는다. 브리핑·알림은 **팀 판정 우선, 없을 때만 자체 규칙**(출처를 `data.source` 에 `team`/`local` 로 남김) |
| **3** | `event_impact.pick`: ready 중 **별점 → 배율 순**으로 고르고, 배율 1.15 이상이면 "조금 더 크게" (`bf925a1` 10:39) | `docs/05-alerting.md` **정렬 확정**(12-06): ready 를 **배율 내림차순**, research_prior 는 뒤, low_sample 제외, 결합 별점은 **표시용**. 실증 별점 경계 1.2 / 1.5. 12-07 재분석(구성 종목 공시 겹침 20%)이 18:20 적재, 결합 별점 19:11 발행 (4,320행) | 별점은 달력 별점이 섞인 값이라 고르는 데 쓰면 실측 근거가 약한 업종이 앞선다 | `ranked()` 를 정렬 확정안대로, 문장 경계를 1.2/1.5 로. 신뢰구간이 없어 "확실히" 는 쓰지 않는다. 숫자는 DB 를 읽으므로 재분석본은 자동 반영 |
| **4** | `precedent.reactions`: 접수일 **당일**을 반영일로 (`0a7e7da` 10:26) | 반응 분석 반영일 규칙 (`sector_disclosure.effective_trading_day`, `3bb0398` 14:52 ~ `8f811ba`): 게시 15:30 전 → 그날, **15:30 이후·시각 모름 → 다음 거래일** | 장 마감 뒤 공시의 경우 공시 **전** 움직임까지 반응으로 셌다 | 같은 규칙으로 고침. 게시 시각이 있으면 15:30 규칙, 없으면 다음 거래일. **시장 조정(초과수익률)은 아직 안 함** — 문장에 "시장 조정 없음" 명시 |
| **5** | 공시 시각: OpenDART `list.json` 날짜만 | DART 웹 '최근공시' 목록을 공시 시각의 정본으로 (`8f811ba` 19:28 `collect_dart_web_time.py`) | "밤사이·오전 공시", 반영일 판단에 시각이 필요 | 같은 원천·같은 파싱으로 `clients/dart_web.py` 추가 (접수번호로 붙이고, 못 찾으면 "시각 미상"). 데이터팀이 Supabase 에 올리면 그쪽을 읽으면 된다 |
| **6** | 하루 알림 2개 + 마지막 칸 아끼기, 로컬 SQLite `push_log` (`a31b3fa`·`c12cfde` 11:20~11:25) | 발송 결정 **2단계 확정**(12-06): `notification_preferences.min_priority` 로 거르고 `daily_cap` 으로 자름, 기록은 `notification_deliveries` | 기준 저장소·장부가 다르다 | **이번엔 바꾸지 않았다.** 장부가 Supabase 쓰기여서 이 서버의 읽기 전용 원칙과 부딪힌다. 쓰기 권한을 줄지 팀이 정해야 한다 (5번 표 S1) |
| **7** | — | 브리핑 흐름 7 설계 (`8f811ba` 19:28): 사실 묶음 + 근거 id + 검증 + 규칙 대체, `briefing_chunks`·`briefing_runs` (마이그레이션 20, **미적용**) | 이 브랜치엔 구조화 브리핑이 없었다 | `app/structured/` 로 새로 만듦 (4번). 시세는 Supabase 가 아니라 키움에서 바로. `briefing_runs` 기록은 읽기 전용이라 안 함 |

**같은 판이라 손대지 않은 것:** 일정 키·지표 이름 (`schedule_family.py` 는 `0da202e` 10:07 이후 그대로), 거시 지표 계열 ID, `instrument_classifications` 업종 연결.

---

## 3. 바꾼 파일

| 파일 | 내용 |
|---|---|
| `app/clients/air_db.py` | 이상치 판정 컬럼 확장(`signal_scope`·`bar_time`·`raw_return`·`beta`·`threshold_on` …), `intraday_covered`(흐름 6 기준 있는 종목), `chunks`(근거 글, 마이그레이션 20 후) |
| `app/analysis/team_anomaly.py` (새) | 팀 판정 고르기·화면 문장·음성 문장. 원인은 말하지 않는다 |
| `app/briefing.py` | 이상 변동을 팀 판정 우선으로 (브리핑·알림). 문장·키 형식은 기존 유지 |
| `app/services/realtime.py` | 흐름 6 대상은 자체 판정 끔, 팀 장중 알림 1분 폴링 |
| `app/analysis/event_impact.py` | `ranked()` 정렬 확정안, 배율 경계 1.2/1.5 |
| `app/analysis/precedent.py` | 반영일 규칙 (15:30·다음 거래일) |
| `app/clients/dart_web.py` (새) | DART 웹 게시 시각 |
| `app/services/market.py` | `intraday_covered`, `posted_times`, `timed_disclosures`, FRED 관측일 포함 조회 (`us_index_closes`·`us_index_etfs`·`fred_macro`) |
| `app/clients/index_fred.py`, `app/schemas.py` | 관측일 `as_of`, S&P500·다우 실지수 계열, 구조화 응답 모델, `NewsItem.posted_at` |
| `app/structured/` (새) | 구조화 브리핑 (slots·facts·writer·verify) |
| `app/main.py` | `GET /v1/briefing/structured` |
| `tests/test_api.py` | `test_alerts` 가 실행 시각(14:30 전후)에 따라 실패하던 것을 고정 |

---

## 4. 구조화 브리핑 — `/v1/briefing/structured`

① 시장 전체 ② 내 종목 ③ 확인할 것. 문장마다 근거 사실 id(`cite`), 못 가져온 것은 `missing`.

- **사실 묶음** (`facts.py`): 숫자·기준시각·단위·잠정 여부를 서버가 고정. LLM 은 옮기기만 한다
- **검증** (`verify.py`): 근거에 없는 숫자(화면 E4·음성 E4s), 공시·뉴스·사건·이상변동 근거 없는 원인 문장(E5), 매매 권유(E6). 과거 반응(precedent)과 업종 반응은 오늘 원인의 근거로 인정하지 않는다
- **대체**: LLM 키·하루 상한이 없거나 두 번 실패하면 규칙 기반 문장
- **시간 창**: 아침 = 전 거래일 15:30 이후, 점심·장마감 = 오늘 08:00 이후, 취침 전 = 15:30 이후. 22:30 은 겨울엔 미국 프리마켓 — 세션은 코드가 정한다
- **설정**: `BRIEFING_LLM_MODEL`(비우면 `LLM_MODEL`), `DART_WEB_TIME`(기본 true)

---

## 5. 꼭 넣어야 하는데 가져오거나 고를 수 없는 것

| # | 항목 | 왜 안 되나 | 제안 |
|---|---|---|---|
| G1 | 시장 전체 외국인·기관 순매수 | 원천 미연결 | 키움 `ka10051`(업종별투자자순매수, 코스피 종합 행) — 외부 정리 글 기준 금액 단위 억원·지수 100배 정수. 실응답 확인 후 연결 |
| G2 | 원·달러 환율, 국고채 금리 | FRED 환율은 주 1회 공표(최대 일주일 지연), 국고채는 없음 | 데이터팀 ECOS 수집에 일별 매매기준율·국고채 3년 추가 → `economic_observations` → 이 서버는 읽기만 |
| G3 | 미국 지수 선물·프리/애프터 가격 | 원천 없음. `usa20100` 세션 구분 미확인 | 키움 해외 조회 확인, 없으면 유료 시세 |
| G4 | 07:30 의 전날 미국 종가 | FRED 공표가 다음 날이라 이틀 전 값일 수 있음 | 지금은 "최신 세션 아님" 표시. 필요하면 ETF 일봉 종가로 대체하고 그렇게 표시 |
| G5 | 실적 발표 예정일 | Supabase 에 없음 | 데이터팀 `collect_disclosure_schedule.py`(KIND 예고) 결과를 `air.events`(stage=scheduled)로 → 이 서버는 `upcoming_events` 그대로 받음 |
| G6 | 흐름 5 판정 대상 목록 | 신호만 기록돼서 "판정했는데 정상" 과 "판정 안 함" 을 구분 못 함 (지금 흐름 5 는 파일럿 10종목) | 판정 대상·날짜를 남기는 표(또는 상태 행)를 데이터팀이 발행 → 장 마감 뒤에도 자체 규칙을 끌 수 있다 |
| G7 | 코스닥 장중 판정 | 흐름 6 이 코스피 보통주만 (규모 경계 보정 전) | 그동안 자체 규칙으로 대체 (출처 `local` 로 표시) |
| G8 | 미국 종목 공시 | 원천 없음 | SEC EDGAR 공개 API (무료, User-Agent 필수) |
| G9 | 업종 강약 (장마감) | 미구현 | `ka10051` 목록의 업종 등락 상·하위 |
| G10 | 시장 주요 뉴스 | 고를 기준이 없음 | 네이버 "코스피"·"뉴욕증시" + 시간 창 + 중복 제거, 상위 2건. 출처 기준은 팀이 정할 것 |
| G11 | 과거 공시 반응의 시장 조정 | `precedent` 는 단순 수익률 | 데이터팀 반응 분석과 같은 시장모형 초과수익률로. 종목 단위 공시 프로필을 데이터팀이 발행하면 교체 |
| G12 | 앤트로픽(ANT) | 상장 티커 확인 안 됨, `US_STOCKS` 에 없음 | 키움 조회로 확인 후 추가. 나스닥이 아니면 거래소 코드도 |
| G13 | 근거 글(RAG) | 마이그레이션 20 미적용. REST 경로는 GET 만 써서 함수 호출 안 함 | 20 적용 + `AIR_DATABASE_URL` 연결이면 자동으로 붙음. REST 로도 쓰려면 함수의 `service_role` 실행 권한이 필요 (20 은 public 에서 회수한다) |

### 팀이 정해야 하는 것
- **S1. 알림 장부를 어디에 둘지.** 데이터팀 확정안은 `notification_preferences` + `notification_deliveries`(Supabase)이고, 이 서버는 SQLite `push_log` 다. Supabase 로 옮기면 이 서버에 쓰기 권한이 필요하다
- **S2. 장중 알림을 누가 판정할지.** 지금은 흐름 6(`realtime_judge.py`, 키움 ka10080 조회)과 이 서버(키움 웹소켓)가 각자 키움을 부른다. 흐름 6 이 정본이면 이 서버의 웹소켓은 화면 시세용으로만 남긴다
