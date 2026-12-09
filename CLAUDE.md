# 키바 백엔드 — Claude Code 작업 메모

영웅문 내 음성 투자 비서 '키바'(기획명 KIWOOM AIR)의 FastAPI 서버. 화면·음성 문장에서는 서비스 이름을 '키바'로 쓴다 (코드·DB의 air 이름은 유지). 자세한 설명은 README.md.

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
2026-12-09 부터 app/·tests/ 는 backend 판(03ce48e)이 바탕이다. 브리핑을 backend 로 합치기 위해서다. 덮어써서 바뀌거나 없어진 briefing 판 파일은 briefing-legacy/ 에 원래 경로로 남겨 두었고(테스트 대상 아님), briefing 에만 있던 기능은 backend 코드 위에 다시 얹었다. 무엇을 얹었는지는 인수인계-briefing.md. 수집기(ecos_market·krx_holidays·disclosure_schedule·dart_web)는 저장소 밖 로컬 폴더 air-local 에서 돈다.
- app/main.py: API 라우트 (/health, /v1/briefing, /v1/chat, /v1/tts, /v1/alerts, /v1/impacts/{code}, /v1/portfolio, /v1/schedule, /v1/users/{id}/settings, reset-delivered)
- app/services/market.py: 데이터 소스 통합. 키 없거나 실패하면 호출하지 않고 빈 값으로 처리 (목업 데이터 없음)
- app/clients/: 외부 서비스마다 파일 하나. kiwoom.py, dart.py(OpenDART), dart_web.py(DART 웹 공시 게시 시각), krx.py, news.py(네이버), fred.py(미국 지수 종가·발표 일정·연준 금리 결정일), supabase.py(팀 Supabase air 스키마 PostgREST GET 전용: 예정 일정·달력 중요도·업종 반응·공시 반응·이상치·거시 지표·환율·국고채), claude.py(질문 분류), elevenlabs.py(음성)
- 예정 일정: 거시 일정(KR:BOK·KR:MODS…)은 모두에게, 종목 공시 일정(KR:KIND:… 유상증자·주총·IR)은 air.event_targets 로 내 보유 종목에 걸린 것만 (supabase.scheduled_rows). 브리핑 점수는 거시 일정 = 달력 별 × 10, 공시 일정 = 그 공시의 별점(3 × 공시 중요도) × (1 + 보유 비중) × 10 (12-09 결정). 화면 카드(/v1/schedule)는 거시 일정 별 = 달력 별, 공시 일정은 별 대신 반응도(react)
- app/analysis/: impact(자산 영향도), anomaly(자체 이상 변동, 장 마감 뒤 종가·지수 차감), team_anomaly(데이터팀 이상치 판정 문장화, 이상 변동은 팀 판정이 정본), importance(중요도: 거시 일정은 달력 중요도, 공시는 측정 반응), disclosure_reaction(데이터팀 공시 반응 측정 결과 읽기·해석), cause(왜 움직였나), precedent(같은 회사 같은 유형 공시의 과거 반응), event_impact(다가오는 거시 일정 × 내 종목 업종의 과거 반응)
- app/briefing.py: 브리핑·알림 생성. 항목 종류마다 함수 하나 (MAKERS). 알림은 같은 종목 공시를 이상 변동에 합치고, 여러 종목은 하나로, 하루 최대 alerts_daily_max 개
- app/market_calendar.py · app/clock.py: 국내 휴장일·거래일 판단 (app/data/krx_holidays.json), 등락이 가리키는 거래일 말('어제'·'지난 금요일')
- app/rules.py · app/chat.py: 음성 대화 (규칙이 모르면 Claude 가 종류만 분류, 답변은 서버가 생성)
- app/speech.py: 읽을 문장 (숫자 표현, 조사, 설명 방식별 문장, public() 공개 문장 표시)
- app/tts.py: 음성 합성 (모의투자는 모두 ElevenLabs, 실서버는 공개 문장만 ElevenLabs 이고 나머지는 서버 안의 Supertonic)
- app/storage.py: 사용자 설정, 전달 기록, 하루 알림 상한 (Supabase 또는 SQLite)

## 규칙
- 답변 문장은 귀로 듣는 용도: 짧게, 마크다운 없이, 숫자는 speech.py 함수로.
- 음성 주문·자동매매는 구현하지 않는다 (기획 제외 범위). 투자 추천·주가 예측 문장 금지.
- 예외: 주문 화면에서 손으로 누르고 확인 창까지 거친 주문만 키움 모의투자 계좌로 보낸다 (/v1/order). ORDER_ENABLED=true + 모의투자 서버 + API_TOKEN일 때만 열리고, 실전 서버면 클라이언트에서도 거절. 음성은 주문 화면을 열고 종목·매수/매도·수량·가격을 채우거나 확인 창을 여는 데까지만 쓴다 (engine.js orderCmd). 키바 대화(음성·LLM 도구)는 /v1/order를 부르지 않고, 확인 창의 '확인'은 사람이 직접 누른다.
- 실제 고객 잔고·개인정보는 외부 AI로 보내지 않는다. 외부 AI 호출은 app/clients/claude.py와 elevenlabs.py에서만 하고, 이 파일들에서 잔고·설정 모듈을 import하지 않는다.
- 모의투자(KIWOOM_USE_MOCK_SERVER=true)에서는 모든 문장을 ElevenLabs로 읽는다. 실서버에서는 speech.public()으로 표시한 문장만 나간다. 잔고·보유·관심 종목으로 만든 문장(업종 반응·이상 변동 원인 등)에는 public()을 쓰지 않는다.
- API 키는 .env에만. 코드·커밋에 넣지 않는다.
- 키움 응답 필드명은 공식 문서(openapi.kiwoom.com)로 확인 후 수정.
- 변경 후 pytest -q 통과 확인.
- 판정·정렬 규칙이 data_analysis 브랜치와 겹치면 data_analysis 최신판을 따른다 (docs/structured-briefing.md). 업종 반응 정렬은 ready → 배율 내림차순, 별점은 표시용.

## 남은 일 (TODO)
- 주주총회·기업설명회(IR) 공시 일정의 주가 반응 산정: 마이그레이션 27 로 새로 추가된 사건이라 데이터팀 공시 반응 측정(12개 유형)에 없다. 지금은 중요도 0.3 기본값, 화면 카드는 '반응 측정 전' (importance.ISSUER_SCHEDULE_DISCLOSURE)
- 화면(air-voice-integration) '이번 주 일정' 카드: /v1/schedule 의 공시 일정은 imp 가 null 이고 react{level,times,text} 를 준다 → 별 대신 react.text 를 보이게 바꾸기
- backend 브랜치로 합치기: 백이 이 브랜치의 app/·tests/ 를 가져간다 (인수인계-briefing.md). 합친 뒤 briefing-legacy/ 는 지운다
- 미국 종목은 이름으로 30개만 인식 (market.py의 US_STOCKS)
- 종목명→코드 매핑을 키움 종목 마스터 전체로 교체
- 알림 푸시(APNs) 및 사용자별 인증
- 서버 일정(상시 런너)에 넣을 것: calendar_sync --publish(마이그레이션 25 운영 적용됨 12-08), ecos_market --daily --publish(평일 09:40·17:40), disclosure_schedule --list-start <어제>(하루 1번 이상). 사용자 PC 는 실행기로 쓰지 않는다
- 1년보다 오래된 환율·국고채 질문: Supabase 에는 최근 1년만 있으므로 ECOS 를 그때 불러 답한다 (앱 서버 .env 에 ECOS_API_KEY 필요). 통계표·항목은 pipeline/ecos_market/README.md
