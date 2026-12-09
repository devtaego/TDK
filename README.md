# KIWOOM AIR 백엔드

영웅문 내 음성 기반 증권 인터페이스 **AIR**의 서버입니다.
iOS 앱(SwiftUI)·애플워치는 음성 인식(STT)·음성 재생·알람(AlarmKit)을 맡고,
이 서버는 **데이터 조회 → 분석 → 말할 문장과 음성 생성**을 맡습니다.

```
[iPhone / Apple Watch]  STT → 질문 텍스트 ──▶  POST /v1/chat     ──▶ 답변 텍스트 → TTS
        알람 울림 → 받기 ──────────────────▶  GET  /v1/briefing ──▶ 브리핑 대본 → TTS
        주기적 확인 ───────────────────────▶  GET  /v1/alerts   ──▶ 이상 변동·중요 공시
                                                   │
                     키움 · OpenDART · KRX · 네이버 뉴스 · FRED · Supabase · Claude(질문 분류만)
```

## 1. 실행

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # .env가 없을 때만. 키는 나중에 채워도 됨
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- http://localhost:8000/docs 에서 모든 API를 바로 눌러볼 수 있어요.
- **키가 하나도 없어도 동작합니다.** 비어 있는 데이터 소스는 호출하지 않고 빈 값으로 처리돼요 (목업 데이터는 없음).
  `/health`에서 어떤 소스가 real/off인지 확인할 수 있어요.
- 테스트: `pytest -q`

> 아이폰 실기기에서 접속하려면 서버 컴퓨터와 같은 와이파이에서 `http://<서버 컴퓨터의 IP>:8000` 으로 호출하세요. 먼저 `API_TOKEN`을 설정하세요. 비어 있으면 같은 와이파이의 누구나 잔고를 볼 수 있어요.

## 2. API

| 메서드 | 경로 | 용도 (기획서 기능) |
|---|---|---|
| GET | `/v1/briefing?slot=morning` | ① 예약 브리핑. slot을 비우면 현재 시각으로 자동 선택 |
| POST | `/v1/chat` | ② 음성 대화 한 턴 (500자까지). `session_id`로 이어서 질문 |
| POST | `/v1/tts` | 문장을 음성(WAV)으로. 고객 정보가 있는 문장은 서버 안에서만 만듦 |
| GET | `/v1/alerts` | ③ 중요 변화 알림 (한 번 알린 건 다시 안 보냄, 기본 하루 2개까지) |
| GET/PUT | `/v1/users/{id}/settings` | 개인 설정 (알람 시간·관심 종목·설명 방식·목소리·말투·음정·속도·알림 여부). 저장할 때는 전체를 보냄 |
| GET | `/v1/portfolio` | 영웅문 AIR 화면용 보유 종목 |
| GET | `/v1/schedule` | 이번 주 일정 카드. 내 종목 공시 일정은 `imp`(별)가 null이고 `react.text`를 보여줌 |
| GET | `/v1/impacts/{code}` | 종목별 사건 영향 별점 (Supabase 읽기 전용) |
| POST | `/v1/users/{id}/reset-delivered` | 시연용: 전달 기록 초기화 |

**slot 종류** (기획서 5. 이용 상황 기준)

| slot | 들어가는 정보 |
|---|---|
| morning | 밤사이 미국 증시, 국내 주요 지표, 자산 요약, 이상 변동, 공시·뉴스, 오늘 일정 |
| lunch / close | 자산 요약, 영향 큰 종목 3개, 이상 변동, 공시·뉴스 |
| night | 미국 증시, 관심 종목, 공시·뉴스 |
| weekend | 주간 자산 변화, 놓친 공시, 다음 주 일정 |

예시:
```bash
curl "localhost:8000/v1/briefing?slot=close"
curl -X POST localhost:8000/v1/chat -H "Content-Type: application/json" \
     -d '{"message":"하이닉스 왜 올랐어"}'
```

## 3. 데이터 분석 (기획서 7장) — `app/analysis/`

| 파일 | 분석 | 방법 |
|---|---|---|
| `impact.py` | 개인 자산 영향도 | 종목별 오늘 평가금액 변화(원) = 보유 비중 × 등락률. 큰 순으로 정렬 |
| `anomaly.py` | 이상 변동 감지 | 데이터팀 판정(`air.anomaly_signals`)이 먼저. 팀 대상 종목(`air.anomaly_universe`)은 그날 팀 결과가 올라왔으면 판정이 없을 때 이상 없음. 나머지는 장중에도 서버가 계산. 팀 β(`air.intraday_baselines`)가 있으면 β×지수 등락을 뺀 움직임이 60일 변동폭의 **3.5배 이상 & 등락률 3% 이상**, β가 없으면 지수 등락을 뺀 움직임이 최근 20일 표준편차의 **2.5배 이상 & 등락률 3% 이상**이면 이상. 미국 종목은 지수를 빼지 않음 |
| `importance.py` | 뉴스·공시 중요도 | 공시는 유형별로 측정한 과거 주가 반응, 뉴스는 제목 키워드로 기본 점수를 정하고 × (0.5 + 보유 비중). 합병·거래정지처럼 기본 점수가 1.0인 공시는 2 + 보유 비중으로 항상 먼저. 일정은 별 하나에 10점 |
| `storage.py` | 정보 중복 | 4일 안에 전달한 뉴스·공시는 빼고, 알림으로 알린 이상 변동은 "앞서 알려드린 대로"로 짧게 |

브리핑 항목은 이 점수로 정렬해 **최대 7개**만 읽습니다 (음성은 길면 끝까지 안 들으니까요).
같은 종목이 이상 변동이면 영향도 항목과 합쳐 한 번만 말해요.

## 4. 음성용 문장 처리 — `app/speech.py`

- `71300` → "7만 1천300 원", `+6.8` → "6.8% 올랐어요" (TTS가 "플러스 육 점 팔 퍼센트"로 읽는 문제 방지)
- 받침에 따라 이/가, 은/는, 로/으로 자동 선택
- 공시 제목의 `ㆍ`, 괄호 제거
- 설명 방식 3단계: **쉬움**(공시 뜻풀이 추가) / **일반** / **투자자**(숫자 위주)

### 음성 합성 — `app/tts.py`

`POST /v1/tts`에 `{"text": "..."}`를 보내면 WAV를 돌려줍니다 (서버 안 44.1kHz, ElevenLabs 24kHz). 앱 내장 TTS 대신 쓸 수 있습니다.

| 항목 | 값 |
|---|---|
| `voice` | `female`(기본) / `male` |
| `tone` | `calm` 차분하게(기본) / `bright` 밝게 / `urgent` 긴급하게 |
| `pitch` | `low` / `normal`(기본) / `high` |

- 비운 항목은 사용자 설정을 씁니다. 속도는 설정의 `speech_rate`를 씁니다.
- `ELEVENLABS_API_KEY`가 있고 모의투자(`KIWOOM_USE_MOCK_SERVER=true`)면 **모든 문장**을 ElevenLabs로 읽습니다. 보낸 문장은 ElevenLabs에 저장됩니다.
- 실서버(`false`)에서는 **공개 문장만** ElevenLabs로 읽습니다: 미국 증시, 국내 지표, 경제 일정(내 종목의 공시 일정은 제외), 정해진 안내말. 서버가 만든 문장과 글자까지 같아야 하고, 자산·종목 문장과 그 밖의 문장은 모두 서버 안에서 읽습니다.
- 실서버에서 브리핑 `script`는 자산 이야기가 섞여 있어 통째로 서버 안에서 읽습니다. ElevenLabs 목소리를 쓰려면 `items`의 `speech`를 하나씩 보내세요.
- ElevenLabs가 실패하면 서버 안의 목소리로 읽습니다. ElevenLabs에는 음정 조절이 없습니다.
- 말투는 속도와 음정을 묶은 프리셋입니다. 실제 감정 연기는 아닙니다.
- 첫 요청 때 모델(약 385MB)을 내려받습니다. 그 뒤에는 인터넷 없이 동작합니다.
- i7-1355U 노트북(배터리 사용)에서 음성 길이의 0.3~1.2배가 걸렸습니다 (7초 답변에 4~8초). 브리핑은 `items`의 `speech`를 하나씩 보내면 더 빨리 시작됩니다.
- 모델 가중치는 OpenRAIL-M 라이선스입니다. 서비스에 넣기 전에 사용 조건을 확인하세요.

## 5. 음성 대화 — `app/chat.py`

- 먼저 규칙(`rules.py`)으로 질문 종류를 고르고, 규칙이 모르는 질문만 Claude(`clients/claude.py`)에 종류를 물어봅니다 (`ANTHROPIC_API_KEY`가 있을 때)
- 답변 문장은 항상 서버가 만듭니다. **잔고·설정·대화 기록·답변은 Claude로 보내지 않습니다** (음성은 위의 ElevenLabs 규칙을 따릅니다)
- 보내는 문장은 종목명을 가리고, 본인 이야기·숫자·개인정보로 보이는 말이 있으면 아예 보내지 않습니다 (`clients/claude.py`)
- 음성이 외부로 나가지 않도록 iOS 앱은 음성 인식을 `requiresOnDeviceRecognition = true`로 맞춰야 합니다
- "그만", "고마워" 등 종료 발화와 "사줘", "팔아" 등 **주문 요청은 LLM 없이 즉시 처리**
  → 음성 주문은 기획상 제외 범위라 실행하지 않고 영웅문 앱으로 안내
- "브리핑 해줘", "기준금리 얼마야", "금리 결정 언제야", "내 종목 뉴스 있어?", "오늘 이상 변동 있어?"도 말로 물을 수 있습니다
- "삼성전자 PER 얼마야": PER·PBR·ROE·주당순이익·시가총액·최근 250거래일 최고가와 최저가 (국내 종목만)
- "이마트 왜 올랐어": 실제 등락률과 같은 방향의 하루 안 기사 제목을 말합니다. 원인이라고 단정하지 않습니다
- "현대차랑 기아 얼마야": 나란히 말한 종목은 한 번에 3개까지 답합니다
- 투자 추천·주가 예측을 물으면 정해진 안내 문장으로만 답합니다

## 6. 실데이터 연결 시 체크

- **키움**: `KIWOOM_USE_MOCK_SERVER=true`면 모의투자 도메인(mockapi.kiwoom.com, KRX만 지원).
  사용 API: 토큰 `au10001`, 잔고 `kt00018`, 시세·PER 등 `ka10001`, 일봉 `ka10081`, 코스피·코스닥 `ka20001`, 미국 시세 `usa20100`, 미국 일봉 `usa06012`, 미국 잔고 `ust21070`.
  응답 필드명(`acnt_evlt_remn_indv_tot`, `stk_dt_pole_chart_qry` 등)은 **공식 문서로 꼭 재확인**하세요.
  토큰은 캐싱해서 재사용합니다 (매번 발급하면 호출 제한에 걸려요).
- **해외 지수·미국 경제 일정**은 FRED(`FRED_API_KEY`), 한국 발표 일정·거시 지표는 Supabase에서 읽습니다. 환율은 원·달러만 있어요 (Supabase).
- 종목명은 서버를 켤 때 DART·KRX 목록을 받아 인식합니다 (약 20초). 미국 종목은 `market.py`의 `US_STOCKS`에 있는 30개를 인식해요 (이름과 티커만 적으면 추가됩니다).

## 7. 보안

- 키움·DART·네이버·Claude·ElevenLabs 키는 **서버 `.env`에만** 둡니다. 앱에 넣지 마세요.
- `API_TOKEN`을 설정하면 모든 `/v1` API에 `Authorization: Bearer <토큰>`이 필요해요.
  (실서비스라면 영웅문 로그인 세션과 연동한 사용자별 인증으로 바꿔야 해요.)
- 주문 API(`/api/dostk/ordr`)는 의도적으로 구현하지 않았습니다.
- 저장소(Supabase)가 응답하지 않으면 대화·브리핑은 기본 설정으로 계속하고, 설정·알림 API는 503을 돌려줍니다.
- 대화 세션은 서버 메모리에만 저장됩니다. 서버를 여러 대로 늘리면 Redis 등으로 옮기세요.

## 8. iOS에서 호출 예시 (Swift)

```swift
import AVFoundation

struct Briefing: Decodable { let script: String }

let synth = AVSpeechSynthesizer()

func playBriefing() async throws {
    let url = URL(string: "http://192.168.0.10:8000/v1/briefing")!
    var req = URLRequest(url: url)
    req.setValue("Bearer <API_TOKEN>", forHTTPHeaderField: "Authorization")
    let (data, _) = try await URLSession.shared.data(for: req)
    let b = try JSONDecoder().decode(Briefing.self, from: data)

    let u = AVSpeechUtterance(string: b.script)
    u.voice = AVSpeechSynthesisVoice(language: "ko-KR")
    u.rate = AVSpeechUtteranceDefaultSpeechRate
    synth.speak(u)
}
```
AlarmKit 알람을 받으면 `playBriefing()`을 호출하고, 다 읽은 뒤 음성 인식을 켜서 `/v1/chat`으로 이어가면 됩니다.

## 폴더 구조

```
app/
  main.py            API 라우트
  config.py          환경설정 (.env)
  schemas.py         요청·응답 모델
  storage.py         Supabase 또는 SQLite: 사용자 설정, 전달 기록
  speech.py          소리 내어 읽을 문장 (숫자 표현, 조사, 항목별 문장)
  tts.py             음성 합성 (성별·말투·음정)
  rules.py           규칙으로 질문 종류 고르기
  briefing.py        예약 브리핑 · 중요 변화 알림 생성
  chat.py            음성 대화 (종류 고르기 → 조회 → 답변)
  services/market.py 데이터 소스 통합 + 캐시 (키 없으면 빈 값)
  clients/           외부 API별 파일 (키움·DART·KRX·네이버·FRED·Supabase·Claude·ElevenLabs)
  clock.py, market_calendar.py  시각과 거래일 (휴장일: data/krx_holidays.json)
  analysis/          impact · anomaly · team_anomaly(데이터팀 판정) · importance · disclosure_reaction · precedent(공시의 과거 반응) · cause(움직인 이유) · event_impact(업종 반응)
tests/               pytest (fixtures.py: 테스트 전용 고정 데이터, 앱 코드에는 목업 없음)
```
