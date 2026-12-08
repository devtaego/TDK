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
이 브랜치는 브리핑과 데이터만 남긴다 (12-08·12-09 정리). 대화·실시간·주문·화면은 air-voice-integration, 서버 음성 합성은 backend 가 들고 있다. 수집기(ecos_market·kiwoom_flows·krx_holidays·disclosure_schedule·dart_web)는 저장소 밖 로컬 폴더 air-local 에서 돈다.
- app/main.py: API 라우트 (/health, /v1/briefing, /v1/alerts, /v1/portfolio, /v1/schedule, /v1/users/{id}/settings, reset-delivered)
- app/services/market.py: 데이터 소스 통합. 키 없거나 실패하면 호출하지 않고 빈 값으로 처리 (목업 데이터 없음)
- app/clients/: kiwoom.py(키움 REST, 국내 지수 ka20001·지수 일봉 ka20006·거래대금 ka10081 포함. 주문·호가 함수는 공유 파일이라 남김), dart.py(OpenDART), dart_web.py(DART 웹 공시 게시 시각), news.py(네이버 뉴스), index_fred.py·calendar.py(미국 지수·일정), supabase.py(팀 Supabase air 스키마 PostgREST GET 전용, backend 와 같은 settings.supabase_http: 예정 일정·업종 반응·달력 중요도·공시 반응·기준금리·이상치·환율·국고채 일별)
- 예정 일정: 거시 일정(KR:BOK·KR:MODS…)은 모두에게, 종목 공시 일정(KR:KIND:… 유상증자·주총·IR)은 air.event_targets 로 내 보유 종목에 걸린 것만 (supabase.is_issuer_event). 브리핑 점수는 그 공시의 별점(3 × 공시 중요도) × (1 + 보유 비중) × 10 (importance.issuer_schedule_score, 12-09 결정). 거시 일정은 달력 별점 × 10
- app/analysis/: impact(자산 영향도), anomaly(자체 이상 변동, 종가·지수 차감), importance(중요도: 거시 일정은 달력 중요도, 공시는 측정 반응), disclosure_reaction(데이터팀 공시 반응 측정 v1 읽기), cause(왜 움직였나), precedent(같은 회사 같은 유형 공시의 과거 반응), event_impact(다가오는 경제 일정 × 내 종목 업종의 과거 반응), flow(수급 문장, 기준은 종목 하루 평균 거래대금의 3%)
- app/analysis/team_anomaly.py: 데이터팀 이상치 판정(air.anomaly_signals 흐름 5·6) 문장화. 이상 변동은 팀 판정이 정본. analysis/anomaly.py 는 팀 판정이 없는 종목의 종가 대체용(장 마감 뒤만, '자체 판정' 은 화면에만 표시, 음성으로는 말하지 않음)
- app/briefing.py: 브리핑·알림 생성, 설명 방식(easy/normal/investor)별 문장
- app/market_calendar.py · app/clock.py: 국내 휴장일·거래일 판단 (app/data/krx_holidays.json, 만드는 코드는 air-local/krx_holidays), 장 시간 기준 시각
- app/speech.py: TTS용 숫자 표현

## 규칙
- 답변 문장은 귀로 듣는 용도: 짧게, 마크다운 없이, 숫자는 speech.py 함수로.
- 음성 주문·자동매매는 구현하지 않는다 (기획 제외 범위). 투자 추천·주가 예측 문장 금지.
- 예외: 주문 화면에서 손으로 누르고 확인 창까지 거친 주문만 키움 모의투자 계좌로 보낸다 (/v1/order). ORDER_ENABLED=true + 모의투자 서버 + API_TOKEN일 때만 열리고, 실전 서버면 클라이언트에서도 거절. 음성은 주문 화면을 열고 종목·매수/매도·수량·가격을 채우거나 확인 창을 여는 데까지만 쓴다 (engine.js orderCmd). 키바 대화(음성·LLM 도구)는 /v1/order를 부르지 않고, 확인 창의 '확인'은 사람이 직접 누른다.
- API 키는 .env에만. 코드·커밋에 넣지 않는다.
- 키움 응답 필드명은 공식 문서(openapi.kiwoom.com)로 확인 후 수정.
- 변경 후 pytest -q 통과 확인.
- 판정·정렬 규칙이 data_analysis 브랜치와 겹치면 data_analysis 최신판을 따른다 (docs/structured-briefing.md). 업종 반응 정렬은 ready → 배율 내림차순, 별점은 표시용.

## 남은 일 (TODO)
- 주주총회·기업설명회(IR) 공시 일정의 주가 반응 산정: 마이그레이션 27 로 새로 추가된 사건이라 데이터팀 공시 반응 측정(12개 유형)에 없다. 지금은 중요도 0.3 기본값, 화면 카드는 '반응 측정 전' (importance.ISSUER_SCHEDULE_DISCLOSURE)
- 화면(air-voice-integration) '이번 주 일정' 카드: /v1/schedule 의 공시 일정은 imp 가 null 이고 react{level,times,text} 를 준다 → 별 대신 react.text 를 보이게 바꾸기
- backend 의 scheduled_events 를 이 브랜치 판(supabase.scheduled_events, codes 인자)으로 바꾸기: backend 판은 전 종목 공시 일정을 모두에게 돌려준다
- 종목명→코드 매핑을 키움 종목 마스터 전체로 교체
- 알림 푸시(APNs) 및 사용자별 인증
- 구조화 브리핑 '시장 전체 외국인·기관 순매수': 오늘 값은 키움 ka10051 을 직접 부른다 (amt_qty_tp=0 이 금액·억원, base_dt 필수, 종합 행 inds_cd 001/101 — stex_tp=1(KRX)이면 접미사 없음, 3(통합)이면 _AL). 1년 분포 기준은 analysis-data evidence/flows/market_investor_check.json. 상세 pipeline/kiwoom_flows/README.md
- 공시 본문 속 예정일을 브리핑 '다가오는 일정'에 붙이기: 기존 air.events/event_versions(stage='scheduled', scope_kind='issuer') + event_targets 에 넣는 동기화 함수(IR 유형 추가) + UPCOMING_SQL 에서 내 종목만 거르기. 상세 pipeline/disclosure_schedule/README.md
- 서버 일정(상시 런너)에 넣을 것: calendar_sync --publish(마이그레이션 25 운영 적용됨 12-08), ecos_market --daily --publish(평일 09:40·17:40), disclosure_schedule --list-start <어제>(하루 1번 이상). 사용자 PC 는 실행기로 쓰지 않는다
- 1년보다 오래된 환율·국고채 질문: Supabase 에는 최근 1년만 있으므로 ECOS 를 그때 불러 답한다 (앱 서버 .env 에 ECOS_API_KEY 필요). 통계표·항목은 pipeline/ecos_market/README.md
