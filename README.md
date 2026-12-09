# 키바 백엔드

영웅문 내 음성 투자 비서 **키바**의 서버입니다. (기획 단계 이름은 KIWOOM AIR였고, 서비스 이름을 키바로 통일했어요. 코드·DB 이름의 `air`는 그대로 둡니다.)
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
| GET | `/v1/briefing/structured?slot=lunch` | ① 구조화 브리핑: 시장 전체 / 내 종목 / 확인할 것, 문장마다 근거 사실 id, 못 가져온 것(`missing`). [docs/structured-briefing.md](docs/structured-briefing.md) |
| POST | `/v1/chat` | ② 음성 대화 한 턴. `session_id`로 이어서 질문 |
| GET | `/v1/alerts` | ③ 중요 변화 알림 (한 번 알린 건 다시 안 보냄) |
| GET/PUT | `/v1/users/{id}/settings` | 개인 설정 (알람 시간·관심 종목·설명 방식·목소리·속도·알림 여부) |
| GET | `/v1/portfolio` | 영웅문 AIR 화면용 보유 종목 |
| POST | `/v1/users/{id}/reset-delivered` | 시연용: 전달 기록 초기화 |
| POST | `/v1/tts` | 문장을 클로바 목소리 mp3로 (`{"text", "rate"}`). 키 없으면 503 → 앱은 기기 TTS |

**slot 종류** (기획서 5. 이용 상황 기준)

| slot | 들어가는 정보 |
|---|---|
| morning | 밤사이 미국 증시, 국내 지표, 자산 요약, 이상 변동, 보유·관심 종목 공시, 일정 |
| lunch / close | 자산 요약, 영향 큰 종목 3개, 이상 변동, 보유·관심 종목 공시 |
| night | 미국 증시, 보유·관심 종목 공시 |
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
| `anomaly.py` | 이상 변동 감지 (자체) | 정본은 데이터팀 판정(`air.anomaly_signals`). 팀 판정이 없는 종목만, **장 마감 뒤 종가로** 시장 지수 등락을 뺀 초과 등락이 최근 40일 변동폭(40일이 안 되면 있는 만큼)의 **2.5배 이상 & 종목 등락 3% 이상**이면 이상. 화면(제목)에만 "자체 판정"을 표시하고 음성으로는 말하지 않음 |
| `importance.py` | 중요도 (0~1) | 거시 일정은 **달력 중요도**(별 1~3). 공시는 데이터팀이 잰 **주가 반응 크기**를 점수로 (확실히 1.3배 이상 0.7~1.0 / 약함 0.5 / 구분 안 됨 0.3), 측정 안 한 회사 상태 사건(합병·거래정지 등)은 1.0. 뉴스·공시 점수 = 기본 점수 × (0.5 + 보유 비중) |
| `priority.py` | 브리핑 순서 점수 (0~100) | 내 포트폴리오에 얼마나 걸려 있나를 먼저 본다. 보유 연관도 P = min(보유 비중 ÷ 20%, 1). 자산 요약 100 · 주간 95 · 이상 변동 50 + 25 × 세기 + 25 × P · 공시 30 + 30 × 중요도 + 15 × P (회사 상태 사건 75 + 15 × P) · 미국 증시 40 + 40 × 미국 종목 비중 · 자산 영향 30 + 40 × 몫 · 거시 일정 10 × 별 × (1 + 반응 업종 보유 비중) · 국내 지표 25. 관심 종목은 공시·일정 대상으로만. 뉴스는 브리핑 항목이 아니라 이상 변동의 근거로만 |
| `cause.py` | 왜 움직였나 | 움직임보다 **먼저** 나온 공시(중요도 0.7 이상) > 관련 보도(움직임 창 안의 기사만, 이유 없는 시세 기사·반대 방향 기사 제외, 비슷한 제목 묶음, 특징주 기사 우선. 원인 단정 없이 "이런 보도가 있었어요", 화면용 `related_news` 최대 2건) > 시장 전체 흐름(그 종목 시장 지수가 같은 방향 1% 이상, 종목 등락의 절반 이상) > 보통 크게 안 움직이는 공시 > 평소 범위 안 순으로 근거 하나를 골라 "~로 보여요"로 말함. 게시 시각을 모르는 공시는 원인으로 단정하지 않음 |
| `precedent.py` | 과거 비슷한 공시 뒤 반응 | 데이터팀 공시 반응 측정 v1(`air.disclosure_reaction_*`)을 읽음: 같은 회사의 같은 유형 공시 최근 3건의 반영일 시장조정 초과수익률 + 그 유형(× 업종·규모) 칸의 전형값. 예측이 아니라 지나간 예시라고 붙임 |
| `event_impact.py` | 다가오는 경제 일정 × 내 종목 | 팀 AIR DB(`data_analysis` 브랜치 파이프라인이 채움)의 예정 일정(한국은행 금리 결정, 물가·국제수지 발표 등)과, 그 발표 다음 거래일 내 종목이 속한 업종이 시장 대비 평소보다 몇 배 움직였는지(업종 반응 프로필). 일정 정렬은 달력 중요도. 근거가 충분한(`ready`, 표본 10회 이상) 것만 숫자로 말하고, 지난 기록이지 예측이 아니라고 붙임 |
| `flow.py` | 수급 문장 | 외국인·기관 순매수 금액을 말하는 기준은 **종목 하루 평균 거래대금(60일)의 3%**, 못 구하면 1억 |
| `storage.py` | 정보 중복 | 24시간 안에 전달한 뉴스·공시는 빼고, 알림으로 알린 이상 변동은 "앞서 알려드린 대로"로 짧게 |

브리핑 항목은 `priority.py` 점수로 정렬해 **최대 7개**만 읽습니다 (음성은 길면 끝까지 안 들으니까요).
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
- 화면이 맡는 것: 호출어 "키바야", 핸즈프리(답한 뒤 다시 듣기), 주변 소음 측정(말소리가 소음보다 충분히 클 때만 질문으로 처리), 억양 조절, 애플워치 목업.
- 브리핑 중 "키바야"로 멈추기(기본 켜짐): 키바가 말하는 동안에도 받아쓰기를 켜 두고, "키바야"(세 글자)로 부르면 바로 멈추고 들어요. "키바야, 삼성전자는?"처럼 이어 말하면 그 질문을 바로 받아요. 키바가 스스로 말하는 "키바예요·키바의"에는 반응하지 않고, 키바가 읽는 문장이 일곱 글자 넘게 그대로 들리면 키바 자기 목소리로 보고 무시해요. 답한 뒤 "브리핑 이어서 들을까요?"로 돌아가요.
- 내 목소리만 알아듣기(시연용): 설정에서 "키바야, 오늘 수익률 어때?"를 세 번 말하면 말소리의 주파수 모양(20개 대역 평균·편차, 숫자 40개)을 이 기기 localStorage(`kiba-voice`)에만 저장해요. 녹음 파일은 저장하지 않아요. 켜 두면 호출어와 말로 끼어들기가 등록한 목소리와 거리가 가까울 때만 반응해요. 주변 사람·TV 소리를 거르는 용도이고, 비슷한 목소리나 녹음 재생은 못 막으니 본인 인증·주문 확인에는 쓰지 않아요. 마이크 소리를 직접 읽어야 해서 claude.ai 화면 안에서는 안 되고, 휴대폰 홈 화면 앱이나 서버 화면에서 돼요.
- 자주 묻는 질문: 물어본 질문을 이 기기(`kiba-fav`)에 세어 두고 2주마다 절반씩 잊어요. 두 번 이상 물은 질문은 대화 화면 추천 줄 맨 앞에 ★와 함께 나와요.
- 기다리는 동안 먼저 말하기: 서버나 AI 답이 0.6초 넘게 걸리면 "잠시만요, 확인해 볼게요." 같은 말을 먼저 하고, 답이 오면 그 말이 끝난 뒤 이어서 말해요.
- 서버 없이 파일로 열면 화면 안의 가상 데이터 엔진으로 돌아가요 (claude.ai 공유 시연용).
- `API_TOKEN`을 켰다면 처음 한 번 주소 뒤에 `?token=<토큰>`을 붙여 열면 저장돼요 (또는 브라우저 콘솔에서 `localStorage.setItem('air-token', '<토큰>')`).

## 5-2. 받아쓰기 보정 — `app/stt_fix.py`

음성 인식이 조금 틀려도 종목·핵심어와 자모 단위로 비교해 맞춰요. 원문에서 종목을 못 찾을 때만 바꾸고, 바꾼 문장은 `/v1/chat` 응답의 `heard`로 돌려줘서 화면에 "이렇게 알아들었어요"로 보여줄 수 있어요.

- "삼천 몇 주" → "삼전 몇 주", "하이닉쓰" → "하이닉스", "엔비디야" → "엔비디아", "수익율" → "수익률"
- "현재가", "삼천원"처럼 원래 뜻이 있는 말은 그대로 둬요.
- 보유 수량 질문도 규칙으로 바로 답해요: "삼전 몇 주 있어?", "나 뭐 갖고 있지?"

## 5-3. 휴대폰 시연 앱 (홈 화면 설치)

음성 화면은 휴대폰에서 열면 설명 패널과 목업 테두리 없이 **화면 전체가 앱처럼** 보여요 (폭 600px 이하 터치 화면, 홈 화면에서 실행, 또는 주소 뒤에 `?app=1`). `?app=0`이면 PC용 시연 화면 그대로.
상단 가운데 `Aa` 버튼을 누르면 글자로 물어볼 수 있어요 (시끄러운 발표장 대비). 시연 중에는 화면이 꺼지지 않게 해요 (지원 브라우저).

1. PC에서 서버 실행: `uvicorn app.main:app --host 0.0.0.0 --port 8000`
2. 휴대폰 마이크는 **HTTPS에서만** 열려요. 가장 쉬운 방법은 무료 임시 터널:
   `cloudflared tunnel --url http://localhost:8000` → 나온 `https://….trycloudflare.com` 주소 뒤에 `/app/voice/`
3. 휴대폰에서 그 주소를 열고
   - 아이폰: Safari 공유 버튼 → **홈 화면에 추가**
   - 안드로이드: Chrome 메뉴 → **앱 설치** (또는 홈 화면에 추가)
4. 홈 화면의 "키바" 아이콘으로 실행하면 주소창 없이 전체 화면으로 열려요.

터널 주소는 누구나 열 수 있어서 키움 계좌 정보가 보일 수 있어요. `.env`에 `API_TOKEN=<아무 긴 문자열>`을 넣고 서버를 다시 켠 뒤, 휴대폰에서 처음 한 번만 `https://….trycloudflare.com/app/voice/?token=<같은 문자열>`로 열면 토큰이 휴대폰에 저장되고 주소에서는 지워져요. 터널은 시연이 끝나면 Ctrl+C로 꺼요.

서버 없이 보여줄 때는 claude.ai 프로토타입 링크를 휴대폰에서 열어도 같은 전체 화면 모드로 동작해요 (가상 데이터 + 12/7 기준 AIR DB 일정 값).

## 5-4. 실시간 체결 시세와 장중 이상 변동 알림 — `app/services/realtime.py`, `GET /v1/stream`

키움 키가 있으면 서버가 키움 웹소켓(주식체결 `0B`)에 보유·관심 종목을 등록하고, 체결이 올 때마다 앱으로 밀어줘요 (SSE).
- 앱: 가격이 체결마다 바뀌고 오른 칸은 빨강, 내린 칸은 파랑으로 잠깐 깜빡여요. 상단에 "실시간 체결 · 체결 시각".
- 장중 이상 변동: 데이터팀 흐름 6(5분봉) 판정을 1분마다 읽어 알림으로만 보내요. 브리핑에는 넣지 않고, 이 서버가 장중에 따로 판정하지는 않아요.
- **하루 알림은 최대 2개** (`alerts_daily_max`, 기본 2). `/v1/alerts`와 실시간 알림이 같은 예산을 써요. 첫 칸은 기준만 넘으면 쓰고, **마지막 칸은 아껴 둬요**: 오늘 보낸 알림보다 점수가 1.2배 이상 클 때만 쓰고, 14:30 이후엔 아끼지 않아요. 동시에 여러 종목이 크게 움직이면 알림 하나로 묶고, 같은 종목의 이상 변동과 중요 공시도 알림 하나로 합쳐요 (공시가 먼저 나왔으면 "… 공시 영향으로 보여요"). 못 보낸 건 다음 브리핑에서 들려줘요 (`app/analysis/alert_budget.py`). "듣고 이유 묻기"를 누르면 "왜 올랐어?"로 이어져요.
- 스트림이 끊기면 5초 간격 조회로 자동 대체, 스트림이 살아 있으면 잔고 조회는 30초 간격.
- 앱이 아무도 안 보고 있으면 1분 뒤 웹소켓을 닫아요. `API_TOKEN`을 켰다면 `?token=`으로 인증.
- 규격(LOGIN → REG, PING 그대로 돌려보내기, 필드 10 현재가·12 등락율·20 체결시간)은 공식 문서로 다시 확인하세요.

## 6. 실데이터 연결 시 체크

- **팀 AIR DB (Supabase, 스키마 `air`)**: `.env`에 `AIR_DATABASE_URL`(서버 측 Postgres 연결 문자열)을 넣으면 켜져요. `/health`의 `air_db`가 `real`로 바뀝니다.
  - 읽는 표: `event_versions`·`events`(예정 일정), `event_instrument_impacts`→`event_sector_impact_profiles`(업종 반응·달력 중요도 `calendar_stars`), `instrument_classifications`·`entities`(업종명), `economic_observations`(기준금리 `BOK_BASE_RATE`), `anomaly_signals`(흐름 5 종가·흐름 6 장중 이상치 판정), `disclosure_reaction_cells`·`_stocks`·`_recent`(공시 반응 측정 v1).
  - `air` 스키마는 RLS로 anon 접근이 막혀 있어서 공개 키로는 못 읽어요. 연결은 **읽기 전용 트랜잭션**으로 열고 쓰기는 하지 않아요.
  - 대화: "금통위 언제야?", "물가 발표 언제야?", "하이닉스 금리 발표 영향 있어?", "기준금리 지금 몇이야?" / 브리핑: 아침·주말에 7일 안의 국내 일정.
  - 종목 중요도는 지금 예정 일정 3건(생산자물가 12/22, 소비자물가 12/31, 금통위 1/14)에만 적재돼 있어요. 나머지 일정은 날짜만 말해요.

- **키움**: `KIWOOM_USE_MOCK_SERVER=true`면 모의투자 도메인(mockapi.kiwoom.com, KRX만 지원).
  사용 API: 토큰 `au10001`, 잔고 `kt00018`, 시세 `ka10001`, 일봉 `ka10081`.
  응답 필드명(`acnt_evlt_remn_indv_tot`, `stk_dt_pole_chart_qry` 등)은 **공식 문서로 꼭 재확인**하세요.
  토큰은 캐싱해서 재사용합니다 (매번 발급하면 호출 제한에 걸려요).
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
  analysis/          impact · anomaly · importance · disclosure_reaction · cause · precedent · event_impact · flow · alert_budget · team_anomaly
tests/               pytest
```


## 모의계좌 주문 (선택)

키바는 말로 주문하지 않아요. 키바가 열어 준 영웅문식 주문 화면에서 손으로 수량·가격을 정하고 확인 창에서 한 번 더 누르면, 키움 **모의투자** 계좌로 주문이 나가요.

- `.env`에 `ORDER_ENABLED=true`. `KIWOOM_USE_MOCK_SERVER`가 true이고 `API_TOKEN`이 있을 때만 열려요. 실전 서버 설정이면 항상 거절해요.
- API: `POST /v1/order` (kt10000 매수 / kt10001 매도, 지정가·시장가), `POST /v1/order/cancel` (kt10003, 미체결 잔량 전부), `GET /v1/orderbook/{code}` (ka10004 10단 호가)
- 접수(주문번호)는 체결과 달라요. 체결되면 보유 종목(kt00018)에 반영돼요.
