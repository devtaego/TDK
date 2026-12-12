# 키바 백엔드 — Claude Code 작업 메모

영웅문 내 음성 투자 비서 '키바'(기획명 KIWOOM AIR)의 FastAPI 서버. 화면·음성 문장에서는 서비스 이름을 '키바'로 쓴다 (코드·DB의 air 이름은 유지). 자세한 설명은 README.md와 docs/ (서버 API는 docs/08-server.md).

## 실행 (Windows)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3
pytest -q
```

## 구조
- app/main.py: API 라우트 (/v1/briefing, /v1/chat, /v1/alerts, /v1/users/{id}/settings, /v1/portfolio)
- app/services/realtime.py: 키움 웹소켓 0B 실시간 체결 → /v1/stream(SSE) + 장중 이상 변동 알림
- app/services/market.py: 데이터 소스 통합. 키 없거나 실패하면 호출하지 않고 빈 값으로 처리 (목업 데이터 없음)
- app/clients/: kiwoom.py(키움 REST, 국내 지수 ka20001 포함), dart.py(OpenDART), news.py(네이버 뉴스), air_db.py(팀 Supabase air 스키마 읽기 전용: 예정 일정·업종 반응·기준금리·이상치)
- app/analysis/: impact(자산 영향도), anomaly(이상 변동), importance(공시·뉴스 중요도), cause(왜 움직였나), precedent(과거 비슷한 공시 뒤 3거래일 반응), event_impact(다가오는 경제 일정 × 내 종목 업종의 과거 반응)
- app/insight.py: 대화·브리핑이 같이 쓰는 '왜 움직였나 + 과거 반응' (LLM 도구 get_move_reason)
- app/briefing.py: 브리핑·알림 생성, 설명 방식(easy/normal/investor)별 문장
- app/chat.py: 음성 대화 (Claude 도구 호출 / 규칙 기반 대체)
- app/speech.py: TTS용 숫자 표현
- app/stt_fix.py: 받아쓰기 보정 (자모 비교로 종목·핵심어 맞춤)
- app/tts.py: 서버 음성 합성 (/v1/tts). 클로바 키가 있으면 클로바 mp3, 없고 맥이면 say(Yuna) m4a, 둘 다 없으면 503
- 호출어: ios/KIBA/KibaWake.swift가 서버 /v1/wake/model(맥에서 학습한 발음 전용 모델: tools/wake/kws, 로그멜+CNN → Core ML. 자료는 tools/wake/make_data.py)과 기준값(KibaWake.json → /health wake_thr)을 받아 기기 안에서 "키바야"를 잡는다 (앱 6판부터). 모델이 없으면 받아쓰기 방식만. 설정 › "키바야" 목소리 녹음은 data/wake/rec와 ~/Documents/KIBA-wake에 저장(학습용, 커밋 안 함, 지우지 않음). 결정·앱 버전·측정 기록은 docs/WAKE.md (호출어 작업 전에 먼저 읽고, 바꾸면 기록)
- app/spk.py: 내 목소리에만 반응 (/v1/wake/verify). 앱 13판이 깨기 직전 최근 2.5초 소리를 보내면 tools/wake/spk_worker.py(speechbrain ECAPA, 상주 하위 프로세스)로 data/wake/rec/owner 등록 목소리와 비교. 준비 전·늦으면 막지 않음. 기준값 data/wake/spk.json (tools/wake/spk_eval.py)
- web/voice/: 음성 화면(키바). 서버에서 열면 /v1 API 사용, 파일로 열면 내장 가상 엔진. 소스는 web/voice/src (head.html·engine.js·ui.js), 수정 후 build.sh로 index.html 생성. 휴대폰에선 html.app 전체 화면 모드 + PWA(manifest.webmanifest, sw.js)

## 규칙
- 답변 문장은 귀로 듣는 용도: 짧게, 마크다운 없이, 숫자는 speech.py 함수로.
- 음성 주문·자동매매는 구현하지 않는다 (기획 제외 범위). 투자 추천·주가 예측 문장 금지.
- 예외: 주문 화면에서 손으로 누르고 확인 창까지 거친 주문만 키움 모의투자 계좌로 보낸다 (/v1/order). ORDER_ENABLED=true + 모의투자 서버 + API_TOKEN일 때만 열리고, 실전 서버면 클라이언트에서도 거절. 음성은 주문 화면을 열고 종목·매수/매도·수량·가격을 채우거나 확인 창을 여는 데까지만 쓴다 (engine.js orderCmd). 키바 대화(음성·LLM 도구)는 /v1/order를 부르지 않고, 확인 창의 '확인'은 사람이 직접 누른다. 확인 뒤엔 키바 주문 비밀번호(숫자 4자리, 서버에 해시만, 실제 계좌 비밀번호 아님)를 손으로 눌러야 5분짜리 주문 토큰이 나오고, /v1/order·cancel은 X-Order-Token이 있어야 받는다 (5번 틀리면 10분 잠금).
- API 키는 .env에만. 코드·커밋에 넣지 않는다.
- 키움 응답 필드명은 공식 문서(openapi.kiwoom.com)로 확인 후 수정.
- 변경 후 pytest -q 통과 확인.

## 남은 일 (TODO)
- 종목명→코드 매핑을 키움 종목 마스터 전체로 교체
- 알림 푸시(APNs) 및 사용자별 인증
