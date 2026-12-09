# KIWOOM AIR 백엔드 — Claude Code 작업 메모

영웅문 내 음성 기반 증권 인터페이스 'AIR'의 FastAPI 서버. 자세한 설명은 README.md.

## 실행 (Windows)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
pytest -q
```

## 구조
- app/main.py: API 라우트 (/v1/briefing, /v1/chat, /v1/tts, /v1/alerts, /v1/users/{id}/settings, /v1/portfolio, /v1/schedule, /v1/impacts/{code})
- app/services/market.py: 데이터 소스 통합. 키 없거나 실패하면 호출하지 않고 빈 값으로 처리 (목업 데이터 없음)
- app/clients/: 외부 서비스마다 파일 하나. kiwoom.py, dart.py, krx.py, news.py(네이버), fred.py(미국 지수·일정), supabase.py(시장 정보 읽기), claude.py(질문 분류), elevenlabs.py(음성)
- app/analysis/: impact(자산 영향도), team_anomaly(데이터팀 이상 변동 판정, 먼저 봄), anomaly(자체 판정. 그날 팀 결과가 올라온 팀 대상 종목은 하지 않음: market.team_judged), importance(중요도), disclosure_reaction·precedent(공시의 과거 반응), cause(움직인 이유), event_impact(업종 반응)
- app/clock.py, market_calendar.py: 시각과 거래일 (휴장일은 app/data/krx_holidays.json)
- app/briefing.py: 브리핑·알림 생성. 항목 종류마다 함수 하나 (MAKERS)
- app/rules.py: 규칙으로 질문 종류 판단 (모르면 None)
- app/chat.py: 음성 대화 (규칙이 모르면 Claude가 종류만 분류, 답변은 서버가 생성)
- app/speech.py: 읽을 문장 (숫자 표현, 조사, 설명 방식 easy/normal/investor별 문장)
- app/tts.py: 음성 합성 (모의투자는 모두 ElevenLabs, 실서버는 공개 문장만 ElevenLabs이고 나머지는 서버 안의 Supertonic. 성별·말투·음정·속도)
- app/storage.py: 사용자 설정, 전달 기록 (Supabase 또는 SQLite)

## 규칙
- 답변 문장은 귀로 듣는 용도: 짧게, 마크다운 없이, 숫자는 speech.py 함수로.
- 음성 주문·자동매매는 구현하지 않는다 (기획 제외 범위). 투자 추천·주가 예측 문장 금지.
- 실제 고객 잔고·개인정보는 외부 AI로 보내지 않는다. 외부 AI 호출은 app/clients/claude.py와 elevenlabs.py에서만 하고, 이 파일들에서 잔고·설정 모듈을 import하지 않는다.
- 모의투자(KIWOOM_USE_MOCK_SERVER=true)에서는 모든 문장을 ElevenLabs로 읽는다. 실서버에서는 speech.public()으로 표시한 문장만 나간다. 잔고·보유·관심 종목으로 만든 문장에는 public()을 쓰지 않는다.
- API 키는 .env에만. 코드·커밋에 넣지 않는다.
- 키움 응답 필드명은 공식 문서(openapi.kiwoom.com)로 확인 후 수정.
- 변경 후 pytest -q 통과 확인.

## 남은 일 (TODO)
- 미국 종목은 이름으로 30개만 인식 (market.py의 US_STOCKS)
- 알림 푸시(APNs) 및 사용자별 인증
