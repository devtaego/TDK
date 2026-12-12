# TDK · 키바(KIWOOM AIR)

팀 _딸깍_ 의 KDA 5기 2차(개발) 프로젝트 저장소입니다.

**키바**는 영웅문(키움증권 앱) 안에서 "키바야" 한마디로 부르는 음성 투자 비서입니다.
출퇴근·운전처럼 화면을 보기 어려운 순간에도 내 계좌가 **왜** 움직였는지 공시·뉴스·과거 반응을 근거로 들려줍니다.
기획명은 KIWOOM AIR이고, 코드와 DB에서는 `air`라는 이름을 씁니다.

> 개발 2026-12-06 ~ 12-11 · 최종발표 2026-12-11 (여의도, 키움증권 현직자 심사)

## 한눈에

| 항목 | 값 |
|---|---|
| 개발 기간 | 2026-12-06 ~ 12-11 새벽, 커밋 약 420개 |
| 구성 | iOS 앱(SwiftUI + WKWebView) · 웹 화면(순수 JS) · FastAPI 서버 · 호출어 모델(PyTorch → Core ML) · 애플워치 앱(확장 방향, 시연 제외) |
| 데이터 | 키움 REST·웹소켓 실시간 체결, 키움 모의투자 주문·예수금, OpenDART, 네이버 뉴스, FRED, 데이터팀 Supabase |
| LLM·음성 | Claude 도구 호출, ElevenLabs TTS·STT, 아이폰 기기 받아쓰기 |
| 호출어 | 2.4MB 모델이 폰 안에서 0.25초마다 판정, 선택형 화자 확인('내 목소리에만 반응') |
| 테스트 | pytest 363개 통과 |
| 앱 판수 | iOS 앱 13판 |

## 문서

| 문서 | 내용 |
|---|---|
| [01. 프로젝트 개요](docs/01-overview.md) | 고객 문제, 타깃, 기능, 하지 않는 것, 차별성 |
| [02. 아키텍처](docs/02-architecture.md) | 앱·웹·서버·외부 데이터·학습 루프 구조, 데이터 분석 로직 |
| [03. 기술 결정과 이유](docs/03-decisions.md) | 왜 이렇게 만들었나 (대안과 버린 이유) |
| [04. 문제 해결 일지](docs/04-troubleshooting.md) | 개발 중 부딪힌 문제 → 원인 → 해결 |
| [05. '키바야' 호출어 모델 여정](docs/05-wake-word.md) | 직접 학습한 호출어 모델의 실패와 개선 기록 (r2 → r5, 화자 확인) |
| [06. 개발 타임라인](docs/06-timeline.md) | 날짜별 개발 흐름 |
| [07. 회고](docs/07-retrospective.md) | 잘한 것, 아쉬운 것, 다음에 할 것 |
| [08. 서버 사용법·API](docs/08-server.md) | 서버 실행, API 목록, 분석 모듈 설명 (예전 서버 README) |
| [09. 브랜치 지도](docs/09-branches.md) | 브랜치마다 무엇이 있고 어디까지 합쳐졌나 |
| [10. 시연 준비와 운영](docs/10-demo.md) | 시연 구성, 화면 공유, 운영 위험과 대응 |
| [11. 남은 과제](docs/11-next.md) | 발표 뒤 할 일, 정리 후보 |
| [호출어 작업 기록](docs/WAKE.md) | 호출어·음성 관련 결정과 측정을 시간순으로 한 줄씩 |

## 폴더 구조

```
app/            FastAPI 서버 (main.py가 시작점)
  analysis/     자산 영향도·이상 변동·중요도·원인·과거 반응·경제 일정 영향·알림 예산
  clients/      키움·DART·뉴스·FRED·KRX·팀 DB(Supabase) 조회
  services/     시세 캐시·실시간 체결(웹소켓)
  chat.py       대화 한 턴 (Claude 도구 호출 + 규칙 기반 대체)
  briefing.py   시간대별 브리핑 대본
  speech.py     귀로 듣는 숫자·조사 처리
  stt_*.py      받아쓰기 보정(종목 자모 비교·전용 언어 모델·후보 고르기)
  tts.py        ElevenLabs·클로바·맥 목소리
  spk.py        '키바야' 화자 확인
  factcheck.py  LLM 답 숫자 검증
web/voice/      키바 웹 화면 (src/engine.js·ui.js → index.html 한 파일)
web/wake-lab/   호출어 학습 실험실 화면
ios/KIBA/       아이폰 앱 (웹 화면 + 호출어 Core ML·받아쓰기·TTS·Face ID·시리 단축어)
ios/KIBAWatch/  애플워치 단독 앱 (확장 방향, 시연·데모 브랜치에는 없음)
tools/wake/     호출어 학습 (make_data → kws/train_kws → export_kws, auto_loop 자동 학습, 화자 확인)
tools/eval/     질문 정확도 측정
tests/          pytest
mascot/         마스코트 '키우바라'·AIR 오브 그림과 애니메이션
docs/           이 문서들
```

## 실행

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # 키는 비워 둬도 동작 (빈 소스는 부르지 않음)
uvicorn app.main:app --host 0.0.0.0 --port 8000
pytest -q                       # 363 passed
```

- 키바 화면: `http://localhost:8000/app/voice/`, API 문서: `http://localhost:8000/docs`
- 아이폰 앱 빌드: [ios/README.md](ios/README.md), 호출어 학습: [tools/wake/kws/README.md](tools/wake/kws/README.md)
- 키·토큰은 `.env`와 `ios/Secrets.xcconfig`(둘 다 커밋 안 됨)에만 둡니다. 녹음 파일·학습 자료(`data/wake/`)도 커밋하지 않습니다.

## 브랜치

- **`main`**: 코드와 문서 전부. 데모 최종 코드(`air-voice-integration` 443e473) + 애플워치 앱 + 문서.
- **`air-voice-integration`**: 시연 맥 서버가 30초마다 따라가는 데모 브랜치. 재시연이 끝날 때까지 그대로 둡니다 ([PR #1](https://github.com/devtaego/TDK/pull/1)).
- 팀원 브랜치(`briefing`·`data_analysis`·`backend` 등)는 [09. 브랜치 지도](docs/09-branches.md)를 보세요.

## 안전 원칙

- 키바 대화(LLM 도구)는 주문 API를 부를 수 없습니다. 주문은 손으로 누르고 → 확인 창 → 주문 비밀번호(또는 Face ID)를 거친 것만 **키움 모의투자** 계좌로 갑니다.
- 투자 추천·주가 예측 문장은 쓰지 않습니다. 과거 반응은 "예측이 아니라 과거 기록"이라고 붙입니다.
