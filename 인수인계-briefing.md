# backend 는 briefing 최신판에 맞춘다 (2026-12-10)

**요청: backend 브랜치의 `app/`·`tests/` 를 briefing 브랜치 최신판으로 그대로 바꿔 주세요.** 따로 골라 합칠 필요 없습니다.

- 기준: backend `f6ff783` (12-09 10:59), briefing `23565d5` 이후 최신 커밋
- backend `f6ff783` 에만 있던 고침은 briefing 에 이미 옮겼습니다 (`0f8e326`, `23565d5`). 그대로 덮어써도 잃는 것이 없습니다
- 확인: backend `f6ff783` 를 체크아웃하고 `app/`·`tests/` 를 briefing 판으로 바꿔 `pytest -q` → **341 passed** (12-10)
- `requirements.txt`·`.env.example`·`pytest.ini` 는 두 브랜치가 같습니다. Supabase 마이그레이션도 새로 필요한 것 없습니다
- 이전 인수인계 `handoff/backend-cause-alerts.patch`·`인수인계-이상치알림-원인.md` 는 이 판에 들어 있어 따로 적용하지 않아도 됩니다

## 가져가는 방법

```powershell
git fetch origin
git checkout backend
git rm -r -q app tests
git checkout origin/briefing -- app tests
pytest -q
git commit -m "briefing 최신판으로 app·tests 맞춤"
```

## backend 기준으로 바뀌는 것

| 영역 | 바뀌는 것 | 왜 |
|---|---|---|
| 이상 변동 판정 | 팀 판정 대상(코스피 보통주, `air.anomaly_universe`)은 **팀 판정만** 쓴다. 그날 판정 행이 없으면 이상 없음 (`market.team_judges`). 예외: 데이터팀이 그날 보류한 종목(`air.anomaly_holds`)과, 종가 판정이 끝났어야 하는데(지난 거래일, 또는 오늘 22시 이후) 실행 기록(`air.anomaly_runs`)이 없는 날은 종가 자체 판정으로 대신한다 (12-10, data_analysis 마이그레이션 31). 표를 못 읽으면 예전대로 (`briefing._team_missed`, `market.close_judgment`) | 팀(흐름 5·6)이 정본. 두 기준을 섞지 않는다 (12-09 결정) |
| | 자체 판정은 팀 대상이 아닌 종목(코스닥·우선주·미국)만, **장 마감 뒤 종가로만** | 장중 자체 판정은 종목당 월 2.3회, 58% 가 시장 급변일에 몰렸다. 장중은 팀 흐름 6 이 맡는다 |
| | 자체 판정 규칙: 지수 등락을 뺀 초과 등락 ÷ **직전 40거래일** 표준편차 ≥ **3배** 이고 등락 3% 이상. 등락 5개 이상이면 있는 만큼으로 | 20일·2.5배는 코스닥에서 종목당 연 7.9번 울렸다. 40일·3배면 연 5.3번으로 팀 종가 판정(연 약 5.8번)과 비슷 (자체-기준-근거.md B1) |
| | 없어지는 backend 코드: `anomaly.detect_beta`, `supabase.anomaly_baseline`(`air.intraday_baselines` 읽기), `supabase.anomaly_ran`, `market.team_judged` | 위 결정으로 쓰지 않는다 |
| | `briefing.find_anomalies` 하나를 브리핑·알림·대화("하닉 이상 변동이야?")가 같이 쓴다. 판정 거래일은 `clock.move_day` | backend 와 같은 구조, 규칙만 위처럼 |
| 왜 움직였나 | 관련 보도: 움직임 시간대(직전 거래일 15:30 ~ 다음 장 시작 전·지금) 기사만, 이유 없는 시세 기사·반대 방향 기사 제외, 같은 기사 묶기 (`cause.related_news`) | 일주일 전 기사나 "5% 상승 마감" 을 이유처럼 읽지 않게 |
| 알림 | 여러 종목 묶음 알림에도 종목마다 짧은 이유 (`Cause.short`), 이상 변동 data 에 `cause_text`·`cause_short`·`related_news` | |
| | 전달 기억: 4일과 직전 거래일 0시 중 이른 때 (`storage.memory_since`) | 설·추석 연휴 뒤 첫날 연휴 직전 공시를 다시 알리던 것 |
| 브리핑 순서 | 점수를 보유 비중 중심으로 (`analysis/priority.py` 새 파일). 자체 판정 점수도 100점에서 멈춤 | 근거: 브리핑-순서-근거.md |
| | 브리핑 항목에서 **뉴스(`news`)·관심 종목 시세(`watch`) 빠짐**. 뉴스는 이상 변동의 근거로만 | 짧은 음성엔 확인된 사건 먼저 |
| 일정 | 공시 일정을 보유 + **관심 종목**까지. `GET /v1/schedule?user_id=` (기본 demo) | |
| 12-10 고침 | 공시 유형에 전환사채·신주인수권부사채·신규시설투자 (`disclosure_reaction.TYPE_RULES`, 데이터팀 disclosure-v2 측정), 관련 보도에서 이유 단서 없는 기사 제외 (`cause.related_news`) | 전환사채는 측정상 1.51배인데 0.5 라 알림·원인 후보가 아니었다. '채용 설명회' 같은 기사를 '왜' 의 답으로 읽었다 |
| 12-10 고침 | 원인일 확률(과거 자료, (RR−1)/RR)이 70% 아래인 공시 유형은 원인 설명을 "~공시 영향일 수 있어요" 로 낮춘다. 지금은 전환사채(58%)만 (`disclosure_reaction.HEDGED_TYPES`) | 전환사채는 측정상 strong 이지만 크게 움직인 날 공시가 원인일 확률이 반반이라 "영향으로 보여요" 는 단정이 세다. 중요도 숫자는 다른 유형과 같은 식이라 손대지 않는다 |
| 12-10 고침 | 대화 "왜 올랐어/떨어졌어" 도 브리핑·알림과 같은 `cause.explain` 으로 이유를 고른다 (`chat.why_reply`). 이상 변동 여부는 `find_anomalies`, 판정이 없으면 z 0 | 대화만 네이버 기사 제목 하나를 거르지 않고 읽어, 같은 종목에 브리핑과 다른 답을 했다. 공시는 보지 않았고 시세 기사도 읽었다 |
| 12-10 고침 | 자체 판정의 그날 국내 등락은 키움 5분봉 정규장 종가(15:30)로 잰다 (`kiwoom.regular_closes`, `market.regular_rate`). 없으면 보류 | 현재가·일봉은 애프터마켓(16:00~20:00)까지 움직여, 저녁·다음 날 아침 판정에 20:00 가격이 들어갔다. 지수는 15:30 종가라 시각이 어긋났다 |
| 12-10 고침 | 팀 판정은 판정 거래일(`move_day`)부터 읽고, 아침·주말에 그보다 이전 판정을 되짚지 않는다 (`team_anomaly.pick`) | 화요일 아침에 지난 금요일 판정을 다시 읽었다. 주말 알림·대화는 1일만 읽어 금요일 판정을 못 찾았다 |
| | 미국 종목 등락 거래일 = 뉴욕 9:30 개장 기준 (`briefing.trading_day`) | 한국 22시 고정이라 겨울 22:00~23:30 에 어제 등락을 '오늘' 로 봤다 |
| | 연준 결정일에서 2027-10-27 빼고 2028-01-26 더함 (`fred.FOMC_DECISIONS`) | 2027-10 회의는 전략 논의만, 금리 결정 없음 (연준 2026-11-12 발표) |
| | 미국 증시 점수 = 40 + 20 × min(미국 지수 크기, 2) + 20 × 미국 종목 비중, 최대 90. FRED 75개 받아 `IndexQuote.z` (`priority.overseas`) | 미국이 평소 1배 이상 움직인 다음 날 코스피 시가 91~93% 같은 방향. backend 는 지금 고정 90 |

## briefing 이 backend 에서 받은 고침 (덮어써도 남는다)

상장폐지 회사 인식 제외, 투자자 방식 손실 '마이너스', 지표 질문에서 엔화·유로·외국 금리 제외(`rules.NOT_MACRO`), 연준 결정 별 3개, 대화의 이상 변동 답도 같은 판정, 테스트에서 키움 연결 끊기. (보유 종목 공시 일정 문장을 비공개로 두는 backend 고침은 옮기지 않았다: 12-09 사용자 결정으로 그 표시를 두지 않는다)

## 화면(air-voice-integration) 쪽에 알릴 것

- 브리핑 응답에 `news`·`watch` 항목이 더 이상 없다
- `/v1/schedule` 의 공시 일정은 `imp: null` + `react{level, times, text}` → 별 대신 `react.text` 표시 (기존 TODO 그대로)
- 장중 이상 변동은 팀 흐름 6 판정만 알림으로 나간다. 서버 자체 장중 판정은 없다

## 다른 인수인계 문서

이상 변동·β → `인수인계-이상변동-베타.md`, 수집 작업·Supabase 적재·넘길 파일 → `인수인계-데이터흐름.md`, 기준값 근거 → `자체-기준-근거.md`.
