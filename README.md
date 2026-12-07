# KIWOOM AIR 백엔드

영웅문 내 음성 기반 증권 인터페이스 **AIR**의 서버입니다.
iOS 앱(SwiftUI)·애플워치는 음성 인식(STT)·음성 합성(TTS)·알람(AlarmKit)을 맡고,
이 서버는 **데이터 조회 → 분석 → 말할 문장 생성**을 맡습니다.

```
[iPhone / Apple Watch]  STT → 질문 텍스트 ──▶  POST /v1/chat     ──▶ 답변 텍스트 → TTS
        알람 울림 → 받기 ──────────────────▶  GET  /v1/briefing ──▶ 브리핑 대본 → TTS
        주기적 확인 ───────────────────────▶  GET  /v1/alerts   ──▶ 이상 변동·중요 공시
                                                   │
                     키움 REST API · OpenDART · 네이버 뉴스 · Claude
```

## 1. 실행

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # 키는 나중에 채워도 됨
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- http://localhost:8000/docs 에서 모든 API를 바로 눌러볼 수 있어요.
- **키가 하나도 없어도 동작합니다.** 비어 있는 데이터 소스는 호출하지 않고 빈 값으로 처리돼요 (목업 데이터는 없음).
  `/health`에서 어떤 소스가 real/off인지 확인할 수 있어요.
- 테스트: `pytest -q`

> 아이폰 실기기에서 접속하려면 Mac과 같은 와이파이에서 `http://<Mac의 IP>:8000` 으로 호출하세요.

## 2. API

| 메서드 | 경로 | 용도 (기획서 기능) |
|---|---|---|
| GET | `/v1/briefing?slot=morning` | ① 예약 브리핑. slot을 비우면 현재 시각으로 자동 선택 |
| POST | `/v1/chat` | ② 음성 대화 한 턴. `session_id`로 이어서 질문 |
| GET | `/v1/alerts` | ③ 중요 변화 알림 (한 번 알린 건 다시 안 보냄) |
| GET/PUT | `/v1/users/{id}/settings` | 개인 설정 (알람 시간·관심 종목·설명 방식·목소리·속도·알림 여부) |
| GET | `/v1/portfolio` | 영웅문 AIR 화면용 보유 종목 |
| POST | `/v1/users/{id}/reset-delivered` | 시연용: 전달 기록 초기화 |
| POST | `/v1/tts` | 문장을 클로바 목소리 mp3로 (`{"text", "rate"}`). 키 없으면 503 → 앱은 기기 TTS |

**slot 종류** (기획서 5. 이용 상황 기준)

| slot | 들어가는 정보 |
|---|---|
| morning | 밤사이 미국 증시, 자산 요약, 이상 변동, 공시·뉴스, 오늘 일정 |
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
| `anomaly.py` | 이상 변동 감지 | 최근 20일 일간 수익률의 표준편차 대비 오늘 등락률이 **2.5배 이상 & 3% 이상**이면 이상 |
| `importance.py` | 뉴스·공시 중요도 | 공시 유형 키워드 가중치(유상증자·합병 등 1.0 / 공급계약·실적 등 0.7) × (0.5 + 보유 비중) |
| `cause.py` | 왜 움직였나 | 오늘 공시(중요도 0.7 이상) > 관련 뉴스 > 시장 전체 흐름(다른 보유 종목 60% 이상이 같은 방향) > 평소 범위 안 순으로 근거 하나를 골라 "~로 보여요"로 말함 |
| `precedent.py` | 과거 비슷한 공시 뒤 반응 | 같은 회사의 최근 3년 공시 중 같은 유형(공급계약·유상증자 등)마다 공시 전날 종가 → 3거래일째 종가 수익률. 2건 이상일 때만 평균·상승 횟수를 말하고, 예측이 아니라 과거 기록이라고 붙임 (DART corp_code 조회 + 키움 ka10081) |
| `storage.py` | 정보 중복 | 24시간 안에 전달한 뉴스·공시는 빼고, 알림으로 알린 이상 변동은 "앞서 알려드린 대로"로 짧게 |

브리핑 항목은 이 점수로 정렬해 **최대 7개**만 읽습니다 (음성은 길면 끝까지 안 들으니까요).
같은 종목이 이상 변동이면 영향도 항목과 합쳐 한 번만 말해요.

## 4. 음성용 문장 처리 — `app/speech.py`, `app/briefing.py`

- `71300` → "7만 1천300 원", `+6.8` → "6.8% 올랐어요" (TTS가 "플러스 육 점 팔 퍼센트"로 읽는 문제 방지)
- 받침에 따라 이/가, 은/는, 로/으로 자동 선택
- 공시 제목의 `ㆍ`, 괄호 제거
- 설명 방식 3단계: **쉬움**(공시 뜻풀이 추가) / **일반** / **투자자**(숫자 위주)

## 5. 음성 대화 — `app/chat.py`

- `ANTHROPIC_API_KEY`가 있으면 Claude가 도구(보유 종목·시세·뉴스·공시·해외 지수·일정)를 골라 조회 후 답변
- 없으면 키워드 규칙으로 답변 (시연·네트워크 불안정 대비). LLM 호출이 실패해도 규칙 기반으로 자동 대체
- "그만", "고마워" 등 종료 발화와 "사줘", "팔아" 등 **주문 요청은 LLM 없이 즉시 처리**
  → 음성 주문은 기획상 제외 범위라 실행하지 않고 영웅문 앱으로 안내
- 투자 추천·주가 예측을 하지 않도록 시스템 프롬프트에 명시

## 5-1. 음성 화면 (키바) — `web/voice/`

http://localhost:8000/app/voice/ 에서 열리는 음성 중심 화면이에요. 서버에서 열면 `/health`를 보고 자동으로 서버 모드가 돼요.

- 브리핑은 `/v1/briefing`, 대화는 `/v1/chat`, 목소리는 `/v1/tts`(클로바 키가 있을 때)를 써요. 설명 방식을 바꾸면 사용자 설정에도 저장돼요 (pro ↔ investor).
- "잠깐", "건너뛰기", "이어서", "천천히", "쉽게 말해줘" 같은 재생 조작은 화면 안에서 바로 처리하고, 나머지 질문만 서버로 보내요.
- 화면이 맡는 것: 호출어 "헤이 키바", 핸즈프리(답한 뒤 다시 듣기), 주변 소음 측정(말소리가 소음보다 충분히 클 때만 질문으로 처리), 억양 조절, 애플워치 목업.
- 서버 없이 파일로 열면 화면 안의 가상 데이터 엔진으로 돌아가요 (claude.ai 공유 시연용).
- `API_TOKEN`을 켰다면 브라우저 콘솔에서 `localStorage.setItem('air-token', '<토큰>')` 한 번.

## 5-2. 받아쓰기 보정 — `app/stt_fix.py`

음성 인식이 조금 틀려도 종목·핵심어와 자모 단위로 비교해 맞춰요. 원문에서 종목을 못 찾을 때만 바꾸고, 바꾼 문장은 `/v1/chat` 응답의 `heard`로 돌려줘서 화면에 "이렇게 알아들었어요"로 보여줄 수 있어요.

- "삼천 몇 주" → "삼전 몇 주", "하이닉쓰" → "하이닉스", "엔비디야" → "엔비디아", "수익율" → "수익률"
- "현재가", "삼천원"처럼 원래 뜻이 있는 말은 그대로 둬요.
- 보유 수량 질문도 규칙으로 바로 답해요: "삼전 몇 주 있어?", "나 뭐 갖고 있지?"

## 6. 실데이터 연결 시 체크

- **키움**: `KIWOOM_USE_MOCK_SERVER=true`면 모의투자 도메인(mockapi.kiwoom.com, KRX만 지원).
  사용 API: 토큰 `au10001`, 잔고 `kt00018`, 시세 `ka10001`, 일봉 `ka10081`.
  응답 필드명(`acnt_evlt_remn_indv_tot`, `stk_dt_pole_chart_qry` 등)은 **공식 문서로 꼭 재확인**하세요.
  토큰은 캐싱해서 재사용합니다 (매번 발급하면 호출 제한에 걸려요).
- **해외 지수·경제 일정은 아직 연결되지 않았어요** (`services/market.py`의 TODO). 지금은 빈 값으로 처리돼서 해당 브리핑·대화 항목은 나오지 않아요.
- 종목명 인식은 `NAME_TO_CODE`에 몇 개만 있어요. 키움 종목 마스터 전체로 교체하면 됩니다.

## 7. 보안

- 키움·DART·네이버·클로바·Claude 키는 **서버 `.env`에만** 둡니다. 앱에 넣지 마세요.
- `API_TOKEN`을 설정하면 모든 `/v1` API에 `Authorization: Bearer <토큰>`이 필요해요.
  (실서비스라면 영웅문 로그인 세션과 연동한 사용자별 인증으로 바꿔야 해요.)
- 주문 API(`/api/dostk/ordr`)는 의도적으로 구현하지 않았습니다.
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
  storage.py         SQLite: 사용자 설정, 전달 기록
  speech.py          TTS용 숫자·등락 표현
  briefing.py        예약 브리핑 · 중요 변화 알림 생성
  chat.py            음성 대화 (Claude 도구 호출 / 규칙 기반)
  services/market.py 데이터 소스 통합 + 캐시 (키 없으면 빈 값)
  clients/           kiwoom.py · dart.py · krx.py · news.py
  tests/fixtures.py  테스트 전용 고정 데이터 (앱 코드에는 목업 없음)
  analysis/          impact.py · anomaly.py · importance.py
tests/               pytest
```
