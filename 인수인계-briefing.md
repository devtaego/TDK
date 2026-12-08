# briefing → backend 인수인계 (2026-12-09)

브리핑 기능은 backend 판으로 합친다. briefing 브랜치에서 만든 기능 중 backend 에 없는 것을
backend 코드 모양 그대로 이 브랜치(`handoff/briefing-to-backend`)에 커밋해 두었다.
backend 위(`03ce48e`)에 쌓은 커밋 5개라 `git cherry-pick 84f5228^..a75aeae` 또는 이 브랜치를 그대로 합치면 된다.
테스트 281개 통과 (`pytest -q`).

## 커밋별 내용

| 커밋 | 무엇 | 없으면 생기는 일 |
|---|---|---|
| `84f5228` | 휴장일 달력 (`app/market_calendar.py`, `app/data/krx_holidays.json`) | 지금 코드는 공휴일을 모른다. 연휴 다음 날 연휴 전 공시를 놓치고, 같은 알림이 한 번 더 나간다 |
| `89e3220` | 원·달러 환율·국고채 3년·10년 읽기 (`supabase.latest_market_rates`, `market.market_rates`, 아침 '국내 주요 지표'·대화) | 기준금리·실업률·성장률만 말한다 |
| `28577d1` | `supabase.scheduled_events(start, end, codes)`: 종목 공시 일정은 내 보유 종목 것만 | 마이그레이션 27 의 KIND 공시 예정일(452건)이 모든 사용자에게 나간다 (한 주 100여 건) |
| `901d11b` | 내 종목 공시 일정 점수 = 그 공시의 별점 × (1 + 보유 비중) | 공시 일정이 거시 일정과 같은 고정 점수로 묻힌다 |
| `a75aeae` | `GET /v1/schedule`: 화면 '이번 주 일정' 카드, 공시 일정은 별 대신 반응도 | 카드가 화면 목업(SCHED)에 머문다 |

## 규칙 요약

### 공시 일정 거르기 (`28577d1`)
- 국내(`KR:`) 일정만 읽는다. 미국은 FRED.
- 사건마다 기간 밖 리비전까지 보고 **최신 리비전이 scheduled 인 것만** 남긴다. 날짜가 바뀐 공시 일정은 옛 날짜에 withdrawn 리비전이 올라오므로 옛 날짜가 빠진다.
- 종목 공시 일정(`KR:KIND:…` 유상증자·주총·IR)은 `air.event_targets`(review_status ≠ rejected)로 **내 보유 종목에 걸린 것만**. codes 를 안 주면 넣지 않는다.
- `scheduled_rows` 는 같은 규칙에 공시 유형(`type_code`)과 걸린 내 종목코드(`codes`)를 붙여 준다. `ScheduleEvent.type_code`·`codes` 가 여기서 채워진다.

### 공시 일정 점수 (`901d11b`, 사용자 결정)
- `importance.issuer_schedule_score(base, weight) = 10 × 3 × base × (1 + weight)` — 별 하나 10점, 공시 중요도 base(0~1)는 별 3개 = 1.0 눈금.
- base: 데이터팀 공시 반응 측정 칸(`air.disclosure_reaction_cells`)이 있으면 그 크기 (strong 0.7 + 0.1 × (배수 − 1), 최대 1.0 · weak 0.5 · none 0.3), 없으면 기존 키워드 표(`importance.base_score`).
- 공시 유형 → 공시 이름: `importance.ISSUER_SCHEDULE_DISCLOSURE` (유상증자결정 · 주주총회소집결의 · 기업설명회(IR)개최).
- 브리핑 '일정' 항목은 점수 순 2건. 거시·미국 일정은 5점 그대로 (backend 는 달력 중요도를 읽지 않는다).
- 공시 반응 읽기 코드는 briefing 의 `analysis/disclosure_reaction.py` 를 가져왔다 (공시 알림 중요도에는 쓰지 않고 일정 점수·카드에만 쓴다).

### 일정 카드 (`a75aeae`)
```
GET /v1/schedule → {"events": [최대 6건]}
공시 일정: {"n","t","imp": null, "kind": "disclosure", "codes": [...], "react": {"level","times","text"}}
거시·미국: {"n","t","imp": 연준 3 / 나머지 2, "kind": "macro"}
```
- react.text: '평소의 1.6배' · '평소와 비슷'(구간이 1을 못 넘음) · '평소보다 크게'/'평소보다 조금 더'(칸의 배수 없음) · '반응 측정 전'(주총·IR).
- **화면(air-voice-integration) 할 일**: imp 가 null 이면 별 대신 react.text 를 보여 주기. 지금 화면은 목업 SCHED 를 쓴다.

## 남은 일
- 주주총회·기업설명회(IR) 공시의 주가 반응 산정: 마이그레이션 27 로 새로 들어온 사건이라 데이터팀 공시 반응 측정(12개 유형)에 없다. 지금은 중요도 0.3, 카드는 '반응 측정 전'. 측정 칸이 생기면 `disclosure_reaction.TYPE_RULES` 에 유형을 더한다.

## 옮기지 않은 것
- **내 종목 일정 비공개 표시(mine)**: 두지 않기로 결정 (2026-12-09). 공시 일정 문장도 다른 일정처럼 `public()` 으로 나간다.
- **프리마켓에 다우·달러 말하지 않기**: backend 브리핑은 FRED 종가만 읽고 장중 시세(DIA·UUP)를 쓰지 않으므로 해당 없음. 장중 시세를 넣게 되면 그때 적용한다.
