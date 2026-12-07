# AIR 한국은행 공식 일정 수집

공식 월간 공표표에서 생산자물가, GDP·국민소득, 국제수지, 통화 및 유동성(M2 관련 발표)을 읽고, 연도별 금통위 결정회의 목록을 조회한다. 다음 해 목록이 아직 비어 있으면 함께 제공한 공식 연간 공고의 날짜를 사용한다. 현재 월부터 다음 두 달의 공표표, 해당 연도의 발표 예정 회차를 수집한다. 금통위처럼 날짜만 있는 경우 시각은 NULL이다. 한국시간 기준이며 PPI·GDP·국민소득의 발표 단계는 따로 유지한다.

```powershell
python -m pip install -r .\requirements.txt
python .\collect_bok_schedule.py
python .\collect_bok_schedule.py --publish
```

첫 실행은 조회 결과를 JSON으로 보여준다. 쓰기를 하려면 AIR DB의 `air.sync_bok_schedule(jsonb)` 함수를 배포하고, Windows 사용자 환경변수 `AIR_SCHEDULE_DATABASE_URL`에 승인된 PostgreSQL 연결 문자열을 저장한다. 키나 연결 문자열을 채팅·코드에 넣지 않는다. `--publish`는 실수로 다른 DB를 쓰지 않도록 해당 변수만 읽는다.

같은 일정 재수집은 새 버전을 만들지 않는다. 날짜나 시간이 바뀌면 같은 사건 ID에 버전을 추가한다. 이미 발표된 사건은 보호된다. 기사 수집기가 쓰는 금통위 날짜 기반 case_key는 예정일 변경에 맞춰 갱신하고, 별도의 회의 슬롯 키와 사건 ID는 유지한다.

```powershell
.\register_schedule.ps1 -ClipboardHost
```

위 명령은 AIR 대시보드 Connect의 Session pooler 호스트 또는 URI를 복사한 뒤 실행하면, 클립보드에서 호스트 이름을 추출하고, 기존 AIR DB 비밀번호는 별도로 숨겨 입력받는다. 연결 URI는 설치 스크립트가 생성한다. 의존성을 준비하고, 실제 수집과 AIR DB 쓰기가 성공한 뒤 07:00·17:00 KST 작업을 등록한다. 연결 정보는 현재 Windows 계정의 DPAPI로 암호화해 로컬에 보관하고, 실행 결과는 schedule-run.log에 기록한다. 작업은 Windows에 해당 계정이 로그인돼 있을 때 실행된다.

국제수지와 통화 및 유동성 지원은 `migration_bop_m2.sql`을 최초 일정 마이그레이션 다음에 적용한다. 가계신용 공표는 통화 및 유동성 일정으로 매핑하지 않는다.

한국 CPI는 국가데이터처 공식 월간 보도계획에서 읽는다. 발표일은 보도계획 표, 식별자는 대상 월 기준이다. 연간을 함께 발표하는 12월 일정은 한 건으로 등록한다. 요청 연·월과 페이지 제목이 다르면 사용하지 않는다. 국가데이터처 페이지 요청이 실패해도 한국은행 일정 수집은 진행한다. 운영 DB 확장에는 `migration_mods_cpi.sql`을 적용한다.
