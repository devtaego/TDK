# 흐름 7 — 정기 브리핑 (아침·점심·장마감·취침 전)

보유·관심 종목을 기준으로 하루 4번 브리핑을 만든다. **재료는 전부 Supabase(AIR)에서 읽는다.**
LLM 은 숫자를 만들지 않는다. SQL 이 꺼낸 사실 목록에서 **고르고, 줄이고, 잇기만** 한다.
쓴 문장마다 근거 사실 id 를 달게 하고, 검증기가 그 숫자가 근거에 실제로 있는지 대조한다.

상태 (2026-12-07): **코드·테스트 완료, 운영 DB 미연결.** 시세·수급 테이블(마이그레이션 20)이
아직 적용되지 않았고 채울 수집기도 없다. 그 전에도 사건·일정 부분은 실제 DB 로 돈다.

---

## 1. 슬롯 4개

| 슬롯 | 기본 시각 | 사건을 보는 창 | 시장 전체 | 내 종목 | 일정 범위 |
|---|---|---|---|---|---|
| `morning` 아침 | 07:30 | 전 거래일 15:30 → 지금 | 미국 지수 종가, 선물, 미국채, 환율, 유가·금 | 직전 가격, 밤사이 공시·사건, 오늘 일정의 과거 반응 | 오늘 23:59 |
| `midday` 점심 | 12:30 | 오늘 08:00 → 지금 | 코스피·코스닥 **장중(잠정)**, 수급, 환율, 국고채 | 현재가·등락률·거래량 배율·종목 수급, 오전 공시 | 오늘 23:59 |
| `close` 장마감 | 16:10 | 오늘 08:00 → 지금 | 코스피·코스닥 **종가**, 수급, 환율, 국고채 | 종가·거래량·수급, 확인된 사건 | 내일 09:00 |
| `night` 취침 전 | 22:30 | 오늘 15:30 → 지금 | 미국 지수·선물, 미국채, 달러, 유가 | 미국 종목 현재가, 장후 공시 | 내일 18:00 |

설정은 `config.json`. 슬롯별로 볼 시세 대상(`market_subjects`), 사건 창 규칙, 초점 문장이 있다.

**세션 이름은 코드가 정한다.** 22:30 KST 는 미국 서머타임 중(3월 둘째 일요일~11월 첫 일요일)에는
정규장 개장 직후지만 **겨울에는 아직 프리마켓**이다. 프롬프트에 "취침 전 = 정규장 초반" 이라 박으면
겨울 내내 틀린다. 그래서 시세 행의 `session`·`as_of` 를 그대로 보여 주고, 지금 열린 세션은
`slots.py` 가 계산해서 LLM 에 알려 준다. (참고: 받은 예시의 점심 브리핑에 "애프터마켓 현재 +1.13%" 가
있는데, 12:30 에는 국내 시간외 시장이 열리지 않는다. 전날 값이 섞인 것으로 보인다. 이 구조에서는
시세마다 기준시각이 붙어 있어 이런 혼동이 글에 그대로 드러난다.)

앱 알람(`user_settings.data.weekday_alarms`, 현재 `07:00 / 12:10 / 18:30 / 23:00`)은 시각이 달라도
`slot_for_local_time()` 이 슬롯 종류로 바꾼다. 알람 시각은 사용자가, 담을 내용은 시장 구조가 정한다.

---

## 2. 구조

```mermaid
flowchart LR
  subgraph SB[Supabase · air 스키마]
    U[(positions / watchlist_items<br/>user_settings.watchlist)]
    N[(market_quotes / market_flows<br/>※ 마이그레이션 20)]
    E[(events · event_versions<br/>event_facts · event_evidence)]
    I[(event_instrument_impacts<br/>sector_impact_profiles)]
    S[(예정 event_versions)]
    A[(anomaly_signals)]
    C[(briefing_chunks<br/>pgvector + 3-gram)]
  end

  U --> R[repository.py<br/>SQL 읽기]
  N --> R
  E --> R
  I --> R
  S --> R
  A --> R
  C -- match_briefing_chunks --> R

  R --> X[context.py<br/>사실 묶음 + id]
  X --> P[prompt.py] --> L[LLM]
  L --> V{verify.py}
  V -- 실패: 1회 재시도 --> L
  V -- 통과 --> O[render.py]
  V -- 두 번 실패 / 키 없음 --> F[템플릿 브리핑] --> O
  O --> BR[(briefing_runs)] --> ND[(notification_deliveries)]
```

### 숫자는 SQL, 이유는 RAG

| 무엇 | 어디서 | 방법 |
|---|---|---|
| 지수·종목 가격, 등락률, 거래량 배율 | `market_quotes` | SQL. 마감시각 이전 최신 행. 배율·bp 는 코드가 계산 |
| 외국인·기관 수급 | `market_flows` | SQL |
| 내 종목에 걸린 공시·사건 | `event_targets` → `event_versions` (+ `event_facts` 숫자) | SQL |
| 사건의 과거 반응 강도 (배율) | `event_instrument_impacts` + `event_sector_impact_profiles` | SQL. `ready` 만 배율을 말하고, 그 밖은 "측정 부족". 별점은 쓰지 않는다 (2026-12-08, 마이그레이션 23) |
| 오늘·내일 일정 + 내 종목 과거 반응 | 예정 `event_versions` + `event_instrument_impacts` | SQL |
| 이상치 판정 | `anomaly_signals` | SQL. "원인은 판정에 포함되지 않음" 을 붙인다 |
| 왜 움직였나를 설명할 근거 글 | `briefing_chunks` | **RAG.** 종목·시간 창으로 먼저 거르고 그 안에서 벡터 + 3-gram 순위 융합 |

벡터 검색으로 숫자를 꺼내면 비슷한 날의 다른 숫자가 섞인다. 그래서 숫자는 전부 구조화 테이블에서
꺼내고, RAG 는 원문 글에만 쓴다. 지금 원문 본문은 DB 에 없어서(`source_documents.raw_ref` 만 있다)
조각은 사건 제목·요약·사실로 만들어진다. 본문을 붙이면(`index_documents.py --body-root`) RAG 의 몫이 커진다.

### 컨텍스트 묶음 (LLM 이 보는 유일한 입력)

```json
{
  "briefing": {"label": "점심 장중 브리핑", "cutoff_at": "...", "kr_session": "정규장", "us_session": "휴장"},
  "facts": {
    "Q6": {"kind": "quote", "display": "삼성전자 70,900원 (-1.25%) 거래량 20일 평균의 0.8배 · 정규장 잠정 · 12/08 12:25 기준", "provisional": true},
    "E1": {"kind": "event", "display": "[계약·수주] 단일판매ㆍ공급계약체결 · 발표 12/08 10:12 · 출처 DART · 계약금액 4,870억원"},
    "S1": {"kind": "schedule", "display": "12/09 08:00 성장 통계: 국민소득(잠정)",
           "links": {"005930": {"impact": "업종 과거 반응 평소 대비 1.38배 (측정 근거 있음)"}}}
  },
  "market":   {"quotes": ["Q1"], "flows": ["F1"], "events": [], "docs": []},
  "holdings": [{"symbol": "005930", "name": "삼성전자", "role": "held",
                "fact_ids": {"quotes": ["Q6"], "events": [], "schedule": ["S1"]}, "no_new_events": true}],
  "schedule": ["S1"],
  "missing":  ["앤트로픽(ANT) 시세 없음 — 12/08 12:30 기준 market_quotes 에 행이 없다"]
}
```

`python run_briefing.py --demo --slot midday --print-context` 로 전체를 볼 수 있다.

### 검증 (verify.py)

| 코드 | 막는 것 |
|---|---|
| E2·E3 | 없는 사실 id 를 달거나, 근거 없이 쓴 문장 |
| **E4** | **근거에 없는 숫자** (반올림을 바꾸거나 지어낸 값) |
| **E5** | **근거 없는 원인** — "때문에·영향으로·여파" 등을 쓰면서 사건·공시·이상치를 cite 하지 않음. "원인은 확인되지 않았다" 는 통과 |
| E6 | 매수·매도 권유 표현 |
| E7 | "데이터 없음" 같은 안내 문장에 숫자 |
| W1~W3 | 빠진 종목, 해석 과다, 긴 문장 (기록만) |

실패하면 오류 목록을 붙여 한 번 다시 쓰게 하고, 그래도 실패하면 **템플릿 브리핑**(사실 display 나열,
해석 없음)으로 보낸다. "잠정"·"해석:" 꼬리표는 렌더러가 붙인다 — LLM 이 빠뜨려도 빠지지 않는다.

---

## 3. 지금 DB 에 있는 것과 없는 것 (2026-12-07 실측)

| 재료 | 상태 | 영향 |
|---|---|---|
| 사용자 종목 | `positions` 0건, `watchlist_items` 0건, `user_settings.watchlist` 1명 1종목(373220) | 조회는 셋을 합친다. 보유는 최신 스냅샷의 수량>0 |
| **종목 이름** | **없다.** `instruments` 2,782건에 이름 컬럼이 없고, issuer 엔티티가 붙은 것도 일부. 373220 이 "373220" 으로 나온다 | `instrument_profiles` 추가 (마이그레이션 20). 키움 `ka10099` 스냅샷으로 채운다 |
| **미국 종목** | **없다.** `listing_venue` 전부 KRX | NVDA·ANT 를 `instruments` 에 넣어야 시세·조회가 붙는다. **ANT 는 실제 상장 티커인지 먼저 확인한다** |
| **시세·수급** | **없다.** 시세 원천은 로컬 parquet | `market_quotes`·`market_flows` 추가. 수집기가 슬롯 10분 전에 `publish_quotes.py` 로 넣는다 |
| 공시·사건 | 사건 140판, 근거 문서 308건 (KIND 거래정지 67, DART 계약 18, 금리 결정 40 …) | 그대로 쓴다 |
| 사건 중요도 | `event_instrument_impacts` 8,040건. **전부 예정 일정(물가·금리)에 붙어 있다** | 일정 섹션에 "이 일정에 내 종목 업종이 과거에 얼마나 반응했나" 로 쓴다 |
| 이상치 | `anomaly_signals` 0건 (흐름 5 발송 미연결) | 들어오면 자동으로 붙는다 |
| 예정 일정 | 국제수지·국민소득·통화량·PPI (12월) | 그대로 쓴다 |

### 발견한 데이터 함정 — 백필 시각

금리 결정 40건(2022~2026)은 2026-12-05 에 한꺼번에 적재돼 `known_from` 이 전부 12-05 다.
`known_from` 으로 창을 자르면 12-05 브리핑에 **40건이 "새 사건" 으로 쏟아진다.**
그래서 사건 시각을 둘로 나눴다 (`repository.py` 의 `OCCURRED`·`KNOWN_OK`).

- **발생 시각** = `announced_at`, 없으면 `announced_date` 00:00 KST → 시간 창(since, cutoff]
- **인지 시각** = `known_from` → cutoff 이후 적재분 제외 (과거 시점으로 다시 돌릴 때 미래 누설 방지)

날짜만 있는 공시(`time_precision='date'`)는 "12/03 (시각 미상)" 으로 표시한다.

---

## 4. 파일

```
config.json              슬롯 정의
run_briefing.py          브리핑 한 건 생성 (CLI)
index_documents.py       RAG 조각 적재 (사건 → briefing_chunks, 선택: 원문·임베딩)
publish_quotes.py        시세·수급 CSV → market_quotes / market_flows
air_briefing/
  slots.py               슬롯·시간 창·세션 (KST/뉴욕 시간대, 서머타임)
  repository.py          Supabase 읽기 SQL 전부. 마이그레이션 20 이 없어도 돈다
  formatting.py          사실 한 줄(display) 표기 — 숫자 표기를 여기서 고정
  context.py             컨텍스트 묶음 조립
  prompt.py              시스템 프롬프트·재시도 메시지
  llm.py                 Anthropic 호출, Voyage 임베딩
  verify.py              출력 검증
  render.py              앱용 글, 푸시 제목, 템플릿 브리핑
  pipeline.py            생성 → 검증 → 재시도 → 폴백
  demo.py                가상 저장소 (숫자 전부 가상)
test_slots.py, test_briefing.py
../../db/migrations/20_briefing.sql
```

---

## 5. 실행

```powershell
cd flows\07-briefing
pip install -r requirements.txt

# 테스트 (DB·네트워크·키 없이). 33개
python -m unittest discover -p 'test_*.py' -q

# DB 없이 끝까지 (가상 값, 템플릿 브리핑)
python run_briefing.py --demo --slot midday --at 2026-12-08T12:30
python run_briefing.py --demo --slot midday --print-prompt      # LLM 에 보낼 내용

# 실제 DB (연결 문자열은 출력하지 않는다)
$env:AIR_BRIEFING_DATABASE_URL = "<Supabase AIR 연결 문자열>"
python run_briefing.py --user-id <uuid> --slot morning --print-context
$env:ANTHROPIC_API_KEY = "<키>"          # 없으면 템플릿으로 내려간다
python run_briefing.py --user-id <uuid> --slot close --save   # air.briefing_runs 에 저장

# 마이그레이션 20 적용 후
python index_documents.py                 # 미리보기
$env:VOYAGE_API_KEY = "<키>"              # 선택. 없으면 3-gram + 최신순
python index_documents.py --publish
python publish_quotes.py --quotes quotes.csv --flows flows.csv            # 검증만
python publish_quotes.py --quotes quotes.csv --flows flows.csv --publish
```

| 변수 | 용도 |
|---|---|
| `AIR_BRIEFING_DATABASE_URL` | Supabase AIR 연결. 다른 DB 변수와 바꿔 쓰지 않는다 |
| `ANTHROPIC_API_KEY`, `AIR_BRIEFING_MODEL` | 문장 생성. 모델 기본값 `claude-sonnet-5-5` |
| `VOYAGE_API_KEY`, `AIR_EMBED_MODEL` | 임베딩. 기본 `voyage-3.5`, **1024차원** (`briefing_chunks.embedding` 과 맞춘다) |

Windows 는 시간대 DB 가 없어 `tzdata` 가 필요하다 (`requirements.txt` 에 있다).

---

## 6. 남은 일

1. **마이그레이션 20 적용.** `vector`·`pg_trgm` 확장을 켠다. `notification_deliveries` 에 `briefing_id` 를 더하고 대상 제약을 바꾼다 (지금 0건이라 지금이 가장 싸다)
2. **시세 수집기.** 국내는 키움 REST(`shared/market-data`)로 지수·종목·투자자별 수급을 슬롯 10분 전에 받아 `publish_quotes.py` 형식으로. 해외 지수·미국 종목·미국채·환율·유가는 **원천 미정** — 약관 확인 후 정한다
3. **종목 마스터.** `instrument_profiles` 를 `ka10099` 스냅샷으로 채운다. 미국 종목은 `instruments` 에 `listing_venue='NASDAQ'` 등으로 넣는다. 약칭(`삼전`, `두에빌`)은 `aliases`
4. **스케줄러.** 사용자별 알람 → 슬롯 → `run_briefing.py --save` → 발송(`notification_deliveries.briefing_id`). 같은 날 같은 슬롯은 한 번만 (`briefing_runs_once`). 발송된 것은 덮어쓰지 않는다
5. **휴장일.** 지금은 평일 = 개장으로 근사한다. 연휴 다음 날 아침 브리핑의 사건 창이 짧아질 수 있다. 국내 휴장일 공고를 `shared/universe/holidays.json` 에 채우면 `previous_kr_close` 를 거래일 캘린더로 바꾼다
6. **원문 본문.** 공시 본문을 `raw_ref` 경로에 두면 `--body-root` 로 조각을 늘릴 수 있다
7. **평가손익.** 수량·평단이 들어오면(`positions.quantity`, `market_value`) `holding_basis` 가 바뀐다. 손익·비중 사실(Q 와 같은 방식, 코드가 계산)을 더한다. 계좌 연동은 법적 확인이 먼저다 (`docs/07-open-items.md`)
8. **검증 규칙 조정.** 실제 LLM 출력으로 E4·E5 오탐을 모아 정규식을 다듬는다
