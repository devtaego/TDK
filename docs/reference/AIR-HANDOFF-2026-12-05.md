# AIR 수집기와 ECOS 후속 작업 인수인계

## 후속 구현 결과 (2026-12-06 KST)

### 최신 후속: 기준금리 발표 시각의 연합뉴스 1보 기준 적용

- 사용자가 과거 기준금리 발표 시점을 **연합뉴스의 결정 속보·1보 최초 송고 시각**으로 통일하도록 지정했다. `air-ecos/yonhap_rate_times.py` 및 `--yonhap-times` 경로를 구현했고 40회 모두 1보 원문 메타데이터를 확인했다. 동결 25회·인상 11회·인하 4회, 공식 결정문과 날짜·금리·방향 일치 확인. 본문·이미지는 저장하지 않는다.
- `article:published_time`을 초 단위로 보존하고 수정 시각은 별도 보관한다. `time_kind=yonhap_first_bulletin_proxy`로 명시하며 `first_public_posting_proven=false`다. 한국은행의 실제 배포 시각이나 시장 전체의 절대 최초 인지 시각을 증명한 것은 아니다. RSS pubDate를 발표 시각으로 대체하지 않는다.
- 규칙 `priority-release-times-v2`. 로컬 180개 중 공식 원문 시각 140·연합뉴스 대용시각 40, 최초 발표창용 179개다. 최근 1년 Supabase 36개 중 공식 시각 28·금리 대용시각 8, 최초 발표창용 35개다. 기존 `event_facts.available_at`과 `source_documents` 시각은 변경하지 않았으므로 분석은 후속 시각 테이블을 사용한다.
- 원본/증거 파일 263개 해시 및 UTC/KST·기간·기록 해시 검사 통과, 오프라인 테스트 71개 통과. 로컬 재처리 중복 180·신규/변경 0, 연합뉴스 캐시 재처리 요청 0·오류 0. 실제 DB 계약 위반 입력 8종 거부, RLS/일반 접근 차단 확인. 기존 관측값 693·발표값 248·사실 127 및 사실 해시 보존.
- 서비스 실행 `c2d9e359-0fc5-437d-94e1-0d7d873f724e`은 규칙 및 근거 36개 갱신(금리 8개 시각 보완), 같은 실행 재적용 `already_applied=true`. 별도 실행 `5ec195d4-3a02-47ce-83bd-c2db3953ac84`은 중복 36·신규/수정 0. 후속 DB 변경은 `yonhap_release_time_storage.sql`. 근거와 현재 영수증은 `air-ecos/data/release-times/yonhap/`, `yonhap-*.json`, 실행 안내는 README다. 기존 v1 영수증은 당시 기록으로 보존한다.
- 2026년 7월 월간 수출입 최초 발표 누락은 그대로이며 후속 상세 보고서를 대신 쓰지 않는다. 팀 공유용 `air-ecos/reports/AIR-ECOS-수집-검증-결과-2026-12-06.docx`는 발표 시각 보완판 10쪽으로 수정했다. 4쪽에 중요지표 시각과 연합뉴스 1보 기준, 5~6쪽에 71개 테스트 및 적재 검증을 반영했고 7쪽의 뉴스 분류기 확장 과제를 유지했다. 전 페이지 렌더 검수 및 원문 하이퍼링크 2개 확인 완료. 아래 절은 연합뉴스 적용 전 단계의 기록이다.

### 이전 단계: 중요 지표 5년 발표 시각

- `air-ecos/priority_release_times.py`, `prepare_release_time_service.py`, `verify_release_times.py` 구현. CPI 60회·GDP 속보 20회·월간 수출입 최초 발표 59회의 원문 시각을 확인했다. 기준금리 40회는 원 결정 시각 미확정으로 유지하며 19회 RSS pubDate는 참고 메타데이터로만 둔다.
- 목표 월간 수출입 60회 중 2026년 7월 최초 발표 자료가 미확보다. 산업통상부의 2026-08-01 11:00 상세 자료는 별도 후속 보고서로 저장해 최초 발표 시각으로 대체하지 않았다. 이를 포함한 로컬 기록은 180개, 원문 시각 확인 140개, 최초 발표창용 분류는 139개다.
- 게시판 날짜와 원문 시점이 수출입 25개·CPI 1개에서 달라 `board_date`와 `release_at_kst/utc`를 분리했다. 기존 `source_documents`의 공개일·시각을 수정하지 않았으므로 새 분석은 후속 시각 테이블을 사용한다. CPI 연말 발표는 달력상 말일보다 1~2일 빠를 수 있다.
- DuckDB `priority_release_times`, `priority_release_time_versions`, JSON 및 Parquet에 5년 자료를 보관했다. Supabase `air.economic_release_times`에는 최근 1년만 36건(시각 28·날짜만 8)을 반영했다. 원문 시각도 최초 웹 접근 시각을 실측했다는 뜻은 아니다.
- 전체 오프라인 테스트 63개 통과. 로컬 재처리 중복 180·신규/변경 0, 서비스 별도 실행 중복 36·신규/수정 0. 원본 파일 해시 223개·UTC/KST·기간 정합성·DB 1년 제한·RSS 근거 오용 거부 검증 통과. 기존 관측값 693·발표값 248·공식 사실 127개와 기존 사실 해시 보존 확인.
- 시각 서비스 성공 `962b7cd6-e8a6-4637-bbd4-f3474aef5f5c`, 동일 자료 재발행 `6f5e159d-efca-411a-a2c3-901c723cb0ef`. 첫 FK 실패 시도는 전체 롤백했고 실행 기록 적재 보완 후 성공했다. 근거는 `air-ecos/data/release-times/`의 JSON 및 영수증, 실행 안내는 README의 중요 지표 발표 시각 절이다. 기존 8쪽 팀 보고서는 이 시각 보완 작업 이전 결과의 스냅샷이다.

### 앞선 수집 및 적재 결과

사용자가 금리·CPI/PPI·고용·GDP/국민소득·소매판매/민간소비·생산/수출입/경상수지·주택가격·제조업재고를 지정하고 **5년치는 DuckDB, 최근 1년만 Supabase**에 저장하도록 확정했다. 아래 원문의 다음 지표 미지정·ECOS 결과 없음은 작성 당시 상태다.

- `air-ecos/collect_indicators.py`, `ecos_client.py`, `series-registry.json` 구현. 공식 메타데이터로 확인한 전국·총계 중심 39개 계열을 실제 호출했다.
- 2021-12-05~2026-12-04: `air-ecos/data/ecos.duckdb` 관측값 3,594건. 2025-12-05~2026-12-04: Supabase `air.economic_observations` 693건. 월·분기는 기간 종료일 기준이며 발표일과 구분한다.
- 전체 성공 실행 `5e02b2db-6a6c-4717-9dbd-bc754138dfff`, 실제 재호출 `11728c65-7d65-42fe-8d05-0fcbdb881675`. 재호출은 로컬 중복 3,594·신규/수정 0, 서비스 중복 693·신규 0. 같은 실행 SQL 재적용은 `already_applied=true`.
- 기준금리 공식 결정문 PDF 40개를 실제 내려받아 날짜·수준·방향과 ECOS를 대조했다. 동결 25·인상 11·인하 4회. 최근 1년 결정문 8개를 기존 사건 8개에 근거로 연결했으며 동결 5회를 포함한다.
- 기존 사실 127건의 작업 전후 해시 `3b9ad46fae05e681cb6c71783eb5db3f` 일치. 기존 다른 작업 자료는 보존했다. 1년 제한은 새 ECOS 관측값 발행에 적용한다.
- 원본 응답·관측시각·값 버전·실행별 관측 이력·Parquet·영수증 보존. 오프라인 테스트 47개 통과. DB 1년 범위 제한·누락 계약 거부·중복 방지 확인.
- 최신 제공 시점은 금리 12/3, CPI 11월, 다수 월별 지표 10월, 경상수지 9월, 실질 GDP 등 3분기, GNI·명목 GDP 2분기다. GNI 3분기 미발표 NULL은 명시적으로 기록하며 0으로 바꾸지 않는다.
- **원 발표문 후속 수집도 구현·실행했다.** 한국은행·국가데이터처·한국부동산원·관세청 원문 522개(발표일 5년 창), 527회차, 명시 수치 1,331건을 로컬에 보관했다. 검색 후보 530개 중 지역별 국제수지 5개·기업규모별 무역 2개·주택 참고자료 1개는 대상에서 제외하고 원본을 보존했다. 금리 PDF 40개와는 별도 집계다.
- Supabase에는 발표일 최근 1년의 원문 103개·104회차·수치 248건만 `economic_release_rounds`, `economic_release_values` 등에 적재했다. 원문 명시 공개시각 71개 외에는 날짜 정밀도를 유지한다. 첫 실행 `9b6ce102-eedf-46b3-8566-c86601a2f97f`; 동일 자료 별도 실행 `22cca30d-7aa4-4e55-9520-897d4e470122`의 신규 문서·회차·수치 모두 0. 같은 실행 재적용은 `already_applied=true`.
- 원문 전체 캐시 재처리 `1f85ca37-6c17-45bb-ad2c-dac64b71f595`는 중복 522·신규 0·오류 0. 최신 GDP 실제 재요청 `76810efd-42c4-4cf9-9082-d16a3678a513`는 HTTP 2회·중복 1·신규 0. 실제 네트워크 재수집과 캐시 재처리를 구별한다.
- **ECOS 최신 스냅샷과 발표 당시 수치는 별개다.** 주요 수치를 추출한 것이며 모든 표·39계열 전체의 최초 발표값 복원을 완료했다는 뜻은 아니다. 2024년 국민계정 기준년 개편 자료가 분기 수치를 ECOS로 안내하므로 2022년 확정·2023년 잠정의 당시 분기값은 복원 불가로 남겼다. 원문은 현재 공개 사본이며 과거 덮어쓰기 판본을 추정하지 않는다. 차이에는 개정뿐 아니라 지수 반올림·기준연도 차이도 포함된다. 기존 사건·사실은 보존했으며 임의 사건을 만들지 않았다. 원유·에너지 재고는 대상이 아니다.

최신 명령·테이블·검증은 `air-ecos/README.md`, 스냅샷 보고서는 `air-ecos/data/collection-verification.json`, `service-verification.json`, 원문 보고서는 `air-ecos/data/official-macro/{archive-verification,value-verification,service-verification}.json`을 읽는다. `official_release_archive.py`·`parse_release_vintages.py`·`prepare_macro_service.py`가 후속 경로다. DuckDB 명령은 각각 종료 후 순서대로 실행한다. 초기 스키마를 다시 실행하지 않는다. 신규 테이블은 RLS 활성화·일반 클라이언트 접근 차단 상태다.

작성일: 2026-12-05, Asia/Seoul. 대상은 이 프로젝트를 새 채팅에서 이어받을 개발 에이전트다. 뉴스 수집기의 현재 구현과 실적, 다른 지표·공시로 확장할 때의 변경점, 바로 다음 ECOS 작업의 시작점을 정리한다.

## 새 채팅에 전달할 요청

아래 내용을 새 채팅에 붙여 넣고, 다음에 처리할 ECOS 지표를 함께 알려주면 된다.

> AIR 프로젝트를 이어서 구현해줘. 작업 폴더는 `C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)`야. 먼저 이 폴더의 `AIR-HANDOFF-2026-12-05.md`를 읽고 연결된 설계·코드·결과 파일을 확인해줘. 이번에는 다음 ECOS 지표의 수집과 공식 자료 검증을 진행할 거야. 기존 기준금리 전용 코드를 살펴보고 공통 수집·저장 기능과 지표별 검증 규칙을 구분해서 확장해줘. 설계 설명으로 끝내지 말고 코드 작성과 소량 실호출, 같은 범위 재실행 검증까지 해줘. ECOS 결과 파일이 실제로 없으면 기존 수집이 완료됐다고 가정하지 마. 키는 기존 로컬 설정을 사용하고 값이나 인증 URL을 출력·복사하지 마. 기존 공식 사건·값과 다른 채팅의 작업을 보존해줘.

다음 ECOS 지표는 이 문서에서 지정하지 않았다. CPI·PPI·GDP 등을 이미 다음 대상으로 확정했다고 가정하지 않는다. 사용자가 전달하는 지표명·통계표·항목을 바탕으로 공식 ECOS 메타데이터에서 코드·주기·단위를 확인한다.

## 작업 위치와 유지할 결정

- 작업 폴더: `C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)`.
- 실행 환경: Windows PowerShell, Python. 날짜·발표시각의 표시 기준은 KST이며 UTC 저장과 구분한다.
- 사용자는 AIR를 비영리 이용으로 명시했고, 유료 뉴스 구매를 원하지 않는다.
- 뉴스 적재 출처는 참세상 공식 API와 GDELT 제공 메타데이터다. 네이버는 조회 전용으로 두었다. 유료 뉴스토어는 비활성 상태다.
- 뉴스 수집에 브라우저 자동화와 증권사 리포트는 사용하지 않는다.
- 실제 수집·실제 적재, 이전 실수집 자료 재처리, 합성 응답 테스트를 구분해서 보고한다.
- 키 값, 전체 `.env`, DB 연결 문자열을 채팅·보고서·공유 파일·ZIP에 출력하거나 복사하지 않는다. ECOS 인증 URL에는 키가 포함되므로 URL과 원래 네트워크 예외를 그대로 로그에 남기지 않는다.
- 기존 Supabase 테이블을 우선 재사용한다. 최초 스키마 SQL을 운영 DB에 다시 적용하는 방식으로 진행하지 않는다.

## 먼저 읽을 파일

| 파일 | 용도 |
|---|---|
| [AIR 데이터 설계](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-data-design-v1.md>) | 사건·문서·점수의 구조, Parquet/DuckDB와 Supabase의 역할 |
| [최초 Supabase 스키마](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-supabase-v1.sql>) | 기본 테이블·제약 조건. 이후 운영 테이블·일정 마이그레이션까지 모두 반영한 단일 최신 스키마 파일은 아님 |
| [사건 유형과 출처 매핑](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-event-type-mapping-v1.md>) | 기존 사건 유형 코드와 별도 작업의 진행 상황. 상단 갱신 요약과 오래된 본문에 상태 차이가 있으므로 코드·DB와 대조 |
| [ECOS 수집기](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/air_ecos_collect.py>) | 현재는 한국은행 기준금리 전용 |
| [ECOS 실행 안내](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/README.md>) | 인증·검증·결과 디렉터리 설명 |
| [외부 뉴스 실행 결과](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/EXTERNAL_NEWS_RESULT.md>) | 현재 뉴스 출처, 명령, 실적, 제한 |
| [뉴스 검증 보고서](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/external-verification-report.json>) | 실제 건수·실행 ID·연결 예시·실패·공식 사실 해시 |
| [공식 일정 수집 안내](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-schedule/README.md>) | 이미 별도로 작성된 금통위·PPI·GDP·국제수지·통화 및 유동성·CPI 일정 경로 |

ECOS의 공식 기준 스냅샷은 [bok-reference.json](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/bok-reference.json>)이다. 뉴스 대조용 [official-snapshot.json](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/official-snapshot.json>)과 용도가 다르다. 뉴스 스냅샷은 로컬 후보 대조용이며 실제 적재 시에는 Supabase의 현재 공식 사실로 다시 확인한다.

## 현재 뉴스 수집기의 동작

구현 파일은 [air_news_collect.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/air_news_collect.py>), 규칙 버전은 `bok-rate-rules-v4`다. 실행 중 LLM이 분류하는 방식이 아니라 Python의 표현·날짜·수치 규칙으로 처리한다.

1. 정책 JSON에서 허용된 출처·API·이용 범위를 읽는다.
2. 기사의 제공사 ID 또는 정규화 URL, 제목, 공개시각, 관측·수집시각을 수집한다. 같은 제공사·ID·내용 해시의 문서는 재사용한다. 수정된 내용은 다른 해시로 보존한다.
3. 현재 규칙은 `MONETARY_POLICY.RATE_DECISION`, 기관 `KR:BOK`만 대상으로 한다. 결정일, 인상·동결·인하, 명시된 금리를 추출한다.
4. 전망, 결정 보도, 발표 후 해설, 혼합·판단 불가를 구분한다. 날짜가 불명확하면 가까운 금통위 날짜를 추정하지 않는다.
5. 명시적 날짜·방향을 기존 공식 사건과 대조한다. 기사에 금리가 명시돼 있으면 공식 값과도 대조한다.
6. 확인된 기사는 기존 사건에 연결한다. 해설·본문 맥락은 `context`, 실제 결정 보도는 `confirmation` 근거로 구분한다. 이 뉴스 경로는 새 사건·사건 버전·공식 금리 사실을 생성하거나 수정하지 않는다.
7. 불명확한 날짜, 전망·혼합, 기관 모호성, 공식 값 충돌, 발행시각 미확인 등은 검토 큐에 남긴다.
8. 로컬에 원시·분석 결과와 실행 영수증을 저장하고, 서비스에 필요한 문서·근거·검토·운영 상태를 Supabase에 적재한다.

### 코드에서 찾을 위치

| 현재 함수·파일 | 담당 |
|---|---|
| `normalize_url`, `stable_hash` | 문서 식별과 내용 버전 |
| `rss_metadata`, `gdelt_metadata`, `wordpress_metadata` | 출처별 입력 어댑터 |
| `ArticleTextParser` | 허용된 본문에서 스크립트·이미지·인용 블록 등을 제외 |
| `classify`, `extract_document` | 현재 기준금리 전용 추출·단계 분류 |
| `match`, `read_snapshot` | 현재 기준금리 전용 공식 자료 대조 |
| `open_store`, `save_local` | DuckDB 중복 방지·분석 기록·Parquet 발행 |
| `run` | 수집·범위/주제 선별·실행·오류·체크포인트 처리 |
| [service_batch.sql](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/service_batch.sql>) | 현재 기준금리 전용 DB 재검증과 원자적 적재 |
| [publish_batch.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/publish_batch.py>) | 이미 수집한 실제 실행의 SQL 생성·적재 |
| [record_service_result.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/record_service_result.py>) | 연결 도구 등으로 실행한 DB 결과를 로컬 manifest·DuckDB에 반영 |

DB 적재 SQL에도 `KR:BOK:RATE_DECISION`, `BOK_BASE_RATE`, 공식 한국은행 제공사 조건이 들어 있다. Python의 검색어·유형 상수만 바꿔서 다른 지표에 적재할 수 있는 범용 구현은 아직 아니다.

## 출처별 이용·시각 처리

| 출처 | 현재 이용 범위 | 시각과 제약 |
|---|---|---|
| 참세상 공식 WordPress API | 비영리 이용 범위의 기사 메타데이터와 허용된 본문. 출처·원문 링크·라이선스 보존. 별도 권리 제한 표시가 있으면 본문 분석 보류 | `date_gmt`를 발행시각으로 사용하고 `modified_gmt`는 수정시각으로 분리. 본문은 로컬 분석 저장소에만 보관 |
| GDELT DOC API | API가 제공하는 제목·링크·원 언론사 등 메타데이터. GDELT 출처 표시. 원 기사 페이지·본문·이미지는 요청하지 않음 | `seendate`는 색인 관측시각인 `source_seen_at`. 기사 발행시각으로 바꾸지 않음. 현재 확보 자료의 발행시각은 NULL |
| 한국은행 RSS | 기존 공식 자료 파일럿 유지 | 외부 언론 기사와 구분 |
| 네이버 검색 API | 별도 조회 전용 코드 유지 | AIR 장기 보관·분류·근거 적재 경로와 연결하지 않음 |
| 뉴스토어 | 유료 구매 제외로 비활성 | 키 발급·구매를 다음 필수 단계로 요구하지 않음 |

관련 정책 파일은 [newscham-policy.json](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/newscham-policy.json>), [gdelt-policy.json](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/gdelt-policy.json>), [source-policy.json](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/source-policy.json>)이다. CLI의 출처 정책 기본값은 여전히 한국은행 RSS이므로 외부 뉴스 실행에는 `--source-policy`를 명시한다.

공식 이용 조건 근거: [참세상 편집규약 제24조](https://newscham.net/about/), [GDELT 이용 조건](https://www.gdeltproject.org/about.html#termsofuse), [네이버 결과 저장·가공 안내](https://help.naver.com/service/30015/contents/17128?lang=ko&osType=COMMONOS), [네이버 검색 API 특약](https://developers.naver.com/products/terms/). 출처의 허용 범위를 다른 출처로 확대 해석하지 않는다.

## 확인된 뉴스 실행 결과

2026-12-05 마지막 뉴스 실적 검증 기준이다. 이 인수인계 작성 과정에서는 추가 뉴스·ECOS 실호출이나 DB 쓰기를 하지 않았다.

| 항목 | 참세상 | GDELT |
|---|---:|---:|
| 이 뉴스 후속 작업에서 신규 적재 | 9 | 0 |
| 이전 실제 수집·적재 자료 | 0 | 11 |
| 현재 두 출처의 고유 문서 | 9 | 11 |
| 기존 사건 연결 | 기사 5건 → 기존 사건 4개 | 0 |
| 검토 대기 | 4, 결정일 불명확 | 11, 발행시각 미제공 |
| 중복 검증 | 같은 범위 실호출·DB 적재 2회, 두 번째 중복 9. 신규 문서·근거·검토 0 | 새 실호출 실패. 이전 실제 자료의 오프라인 재처리 2회에서 두 번째 중복 11. 기존 DB 영수증 재적용은 `already_applied` |

- 참세상 범위: 2022-01-01~2026-12-05, 검색어 `기준금리`, API 결과 29건 중 관련 9건. 완전한 과거 기사 아카이브를 확보했다는 의미는 아니다.
- 참세상 첫 성공 실행: `39285413-f652-427e-b9a3-ff56c3132d36`. 재실행: `bb4db330-be1b-4c8e-be40-5c4bfc70a04a`.
- GDELT 이전 실제 성공 실행: `9a69c5c5-a739-41d0-adb0-35d34ea0b56e`, 범위 2026-11-25~2026-11-27. 이후 갱신 세 번은 네트워크 실패·HTTP 429·연결 오류였다. 기존 11건을 새 수집 건수로 계산하지 않는다.
- 연결 예: [참세상 금리 인상 해설](https://newscham.net/117121/) → `KR:BOK:RATE_DECISION:2026-08-27`. 다른 두 기사도 같은 2026-11-26 결정에 각각 근거로 보존했다. 연결 5건은 모두 `context`다.
- 금통위 확정 자료 하위 집합의 사건 40건·공식 금리 사실 80건은 작업 전후 동일했다. 사실 행 해시: `650047376701e194db1a898316074114`. 이는 AIR 전체 사건 건수가 40개라는 뜻이 아니다.
- 두 출처의 문서·승인 근거·검토 항목의 중복 그룹은 각각 0이었다.
- 합성 응답 단위 테스트 64개 통과. 실제 참세상 수집·DB 적재와 GDELT 이전 실자료 재처리는 별도 검증이다.

### 저장소와 Supabase 상태

원시·분석 데이터는 로컬 DuckDB와 실행별 누적 Parquet 스냅샷에 둔다. [뉴스 data 폴더](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/data>) 아래 `news.duckdb`, `runs/<run_id>/raw_metadata.parquet`, `analysis.parquet`, `batch.json`, `manifest.json`, `service.sql`, `supabase-result.json`을 사용한다. 실행별 Parquet은 해당 시점의 누적 자료이므로 현재 실행의 선택 건수와 전체 파일 행 수를 혼동하지 않는다. 허용된 참세상 본문은 `batch.json`·적재 SQL에서 제거한다.

Supabase AIR 프로젝트 ID는 `aoltrwcziuyhdhdsztbq`, 데이터 스키마는 `air`다. 서비스 문서·근거는 `source_documents`, `event_evidence`를 쓴다. 운영에는 `source_registry`, `collection_runs`, `collection_checkpoints`, `processing_queue`, `processing_errors`, `event_review_queue`를 재사용했다. 공식 사건·사실은 `events`, `event_versions`, `event_facts`를 대조한다.

실제 DB 적재는 연결된 Supabase 도구로 수행했다. 새 터미널에서의 직접 PostgreSQL 적재는 프로세스 환경변수 `AIR_DATABASE_URL`이 있어야 한다. 현재 수집기의 이 변수는 로컬 `.env` 자동 로딩 대상이 아니다. 직접 연결 경로는 자격증명이 없어 실접속 검증하지 못했으며 같은 SQL을 연결 도구로 검증했다.

운영 확인은 [verify_external_service.sql](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/verify_external_service.sql>)을 사용한다. 증거 파일은 [external-pilot 폴더](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-news/data/external-pilot>)에 있다. `collection_checkpoints.last_run_status`는 생성 컬럼이므로 INSERT/UPDATE 대상에 포함하지 않는다.

실패는 실행·오류 테이블에 남기고 성공 체크포인트는 전진하지 않는다. HTTP 429는 `Retry-After`와 다음 프로세스까지 유지되는 대기 기한을 지원하며, 유효한 헤더가 없으면 60초를 적용한다. 대기 중 새 실행은 HTTP 요청 없이 실패를 기록한다. 뉴스 상시 수집 스케줄러는 아직 배포하지 않았다.

## ECOS 현재 상태와 다음 작업

### 실제로 있는 것과 없는 것

- [현재 ECOS 수집기](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/air_ecos_collect.py>)의 통계표는 `722Y001`, 항목은 `0101000`, 주기는 일별 `D`로 고정돼 있다. 한국은행 기준금리 전용이다.
- 키 설정 파일 [air-ecos/.env](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/.env>)가 있다. 스크립트가 옆의 `.env`에서 `ECOS_API_KEY`를 읽고, 파일에 해당 항목이 없으면 프로세스 환경을 사용한다. 키 값은 이 문서 작성 때 읽거나 출력하지 않았다.
- 과거 대화에서 ECOS 실제 인증 호출은 인증·응답 수신 후 데이터 검증까지 도달했다. 당시 요청 종료일 2026-12-04만 누락돼, 마지막 날짜 하나가 빠진 경우 검증된 종료일까지 저장하도록 수정했다.
- **현재 확인 시 `air-ecos/data` 폴더가 없다. 따라서 ECOS 실제 결과 저장 완료로 처리하면 안 된다.** 결과 manifest는 출력 폴더 바로 아래가 아니라 `ecos-verified_<기간>_<해시>/manifest.json` 안에 생성되는 구조이므로 이후 재확인할 때 하위 폴더도 검사한다.
- 별도의 [reference manifest](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/reference/bok-reference_2021-12-05_2026-12-04_0343d86241ed6d93/manifest.json>)는 있다. `mode=bok-reference`, `daily_rows=1826`, `decision_rows=40`, `raw_pages=0`, `ecos_verified=false`다. 공식 변경표로 재구성한 자료이며 ECOS API 실수집 결과가 아니다.
- [bok-policy-decisions-5y.parquet](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-ecos/bok-policy-decisions-5y.parquet>) 및 [루트 기준금리 파일럿](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-bok-rate-pilot.parquet>)도 있다는 이유만으로 ECOS 인증 수집 완료를 추정하지 않는다.

### 기존 ECOS 코드의 검증·발행 방식

`fetch_ecos`는 페이지당 최대 500행을 받고 코드·날짜·중복·페이지 수·값 형식을 검사한다. `expected_data`는 공식 변경표와 회의일 목록에서 일별 기대 금리와 결정 자료를 만든다. `validate`는 일별 커버리지와 공식 값 일치를 확인한다. **마지막 요청 날짜 하나만 빠진 경우**에는 검증 종료일을 하루 줄인다. 중간 날짜 누락·추가 날짜·값 충돌은 실패시킨다.

`publish`는 `daily_rates.parquet`, `decisions.parquet`, 실제 인증 호출의 `ecos-page-*.json`, `manifest.json`을 하나의 결과 디렉터리에 발행한다. manifest에 요청 종료일, 실제 종료일, 누락 날짜, 커버리지와 `ecos_verified`를 남긴다. 같은 입력은 같은 결과 경로를 사용한다. 기존 reference 범위는 2021-12-05~2026-12-04이며 범위를 확장하려면 기준 스냅샷도 갱신해야 한다.

### 다음 채팅에서 바로 진행할 순서

1. 출력 디렉터리와 하위 manifest를 다시 확인해, 그 사이 사용자가 재실행했는지 판단한다. 실제 원본 JSON과 `ecos_verified`·행 수·기간을 함께 확인한다.
2. 사용자가 지정한 다음 ECOS 지표의 공식 통계표·전체 항목 코드·주기·단위·대상 기간을 확인한다. 현재 기준금리 코드를 그대로 덮어쓰지 않고 기존 경로를 보존한다.
3. 공통 인증·HTTP·페이지 처리·원본 보존·Parquet 발행·실행 기록과, 지표별 응답 해석·기대값 검증을 분리한다.
4. 해당 지표의 작은 범위를 실제 호출하고 행·차원·주기·단위·누락을 검증한다. 같은 범위를 다시 실행해 중복·수정 자료의 처리를 확인한다.
5. 검증된 공식 관측값을 기존 AIR 사건·일정에 어떻게 연결할지 정한다. 실제 통계 값 수집과 발표 일정 수집의 완료 여부를 각각 보고한다.

현재 기준금리 경로를 소량 재확인하는 명령은 다음과 같다. 새 지표의 명령은 지표 정의 후 따로 만든다.

```powershell
Set-Location -LiteralPath 'C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)'
python air-ecos/air_ecos_collect.py --start 2026-11-25 --end 2026-12-04 --output air-ecos/data
```

이 명령은 ECOS를 실제 호출한다. 파일 확인만 하는 문서 작성 단계에서 실행한 명령은 아니다. 네트워크가 샌드박스 때문에 막히면 도구의 권한 요청 절차를 사용하고, 실패를 수집 완료로 바꾸지 않는다.

## 다른 지표로 확장하는 경계

아래는 다음 구현의 설계 기준이다. 범용 플러그인 구조가 이미 구현됐다는 뜻은 아니다.

| 구분 | 재사용할 부분 | 지표마다 추가·분리할 부분 |
|---|---|---|
| 입력 | 인증 비밀 처리, HTTP 오류·호출 제한, 실행 기록, 저장 | API 계약, 통계표·항목 코드·주기, 본문 이용 범위 |
| 식별 | 제공사 ID·내용 해시·출처 보존 | 기관·지표·대상 기간·발표 회차·발표 단계의 의미 |
| 추출 | 문서에서 후보를 만들고 모호하면 검토하는 흐름 | CPI·PPI·GDP·고용 등 각각의 수치·단위·비교 기준·표현 규칙 |
| 공식 자료 대조 | 공식 값 우선, 충돌 보류, 현재 DB 재확인 | 기준금리 날짜·방향 대조를 지표별 기간·차원·발표 회차 대조로 교체 |
| 발행 | Parquet/DuckDB와 서비스 DB 분리, 원자적 적재, 중복 방지 | 공식 수치 수집기의 사건·버전·사실 작성 규칙과 뉴스 근거 연결 규칙을 구분 |

지표 정의에는 최소한 기관, 기존 AIR `type_code`, `metric_code`, 공급자 통계표와 항목들, 주기, 단위, 대상 기간 형식, 계절조정·비교 기준, 발표 단계와 정정 처리를 명시한다. 정의의 실제 저장 위치·스키마는 기존 DB를 읽은 뒤 정한다.

다음 구분은 유지한다.

- ECOS 관측 대상 기간과 발표일은 다르다. 통계의 `TIME`을 뉴스·사건의 공개시각으로 바꾸지 않는다.
- 전년동월비와 전월비, 명목과 실질, 원계열과 계절조정, 속보·잠정·확정을 분리한다.
- 통계 API에서 지금 받은 과거 값만으로 당시 최초 발표값·시장 예상값·당시 알려진 시각을 확보했다고 주장하지 않는다. 원본 응답·수집시각·수정 이력을 보존한다.
- 기준금리의 일별 연속성 검사나 마지막 하루 누락 예외를 월별·분기별 지표에 그대로 적용하지 않는다. 0과 음수의 유효성, 누락 규칙도 지표별로 정한다.
- 사용자가 이전 단계에서 제외한 시장 컨센서스를 임의로 끼워 넣지 않는다. 실제치와 이전 값의 차이는 시장 예상 대비 차이와 구분한다.
- 발표 예정일이 바뀌었다고 사건을 중복 생성하지 않도록 이미 있는 일정 식별 규칙과 조정한다.

## 공시로 확장하는 경계와 이미 있는 별도 작업

공통 목표는 ‘공식 자료로 사건을 식별하고, 여러 뉴스·공시를 그 사건의 근거로 보존’하는 것이다. 예를 들어 실적 공시와 뉴스 여러 건은 실적 사건 하나의 공식 근거·보조 근거가 된다.

뉴스 수집기의 중복 제거·문서 저장·근거 연결·검토 큐·운영 기록은 재사용할 수 있다. 공시에는 접수번호·기업 식별·공시 유형·대상 회계기간·연결/별도·주요 수치 등의 추출과, 신규 사건·정정·철회·버전 처리가 필요하다. 기존 기준금리용 SQL에 공시를 넣는 방식으로 우회하지 않는다. 확인 가능한 날짜만 제공되는 자료에는 임의의 분 단위 공개시각을 붙이지 않는다.

**별도 공시 코드와 결과가 이미 있으므로 ‘공시 구현이 전혀 없다’고 판단하지 않는다.** 이 뉴스 작업에서는 그 코드를 범용 수집기에 통합하거나 실행 상태를 재검증하지 않았다. 공시 작업을 시작하면 다음을 먼저 읽는다.

- [collect_opendart_sample.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-events/collect_opendart_sample.py>): 공시 표본 수집 코드.
- [collect_dart_all.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-events/collect_dart_all.py>): 기간별 공시 수집 코드.
- [opendart_config.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-events/opendart_config.py>): 기존 인증 설정 경로. 실제 키를 출력하지 않는다.
- [kind_probe_halt.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-events/kind_probe_halt.py>)와 [KIND 매핑 코드](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-events/kind_full_mapping.py>).
- 사건 유형 매핑 문서의 갱신 요약에는 계약·배당·거래정지 표본 적재가 기록돼 있다. 이 인수인계의 뉴스 검증과 별개이므로 기존 DB의 접수번호·사건 키·버전과 확인한 뒤 재사용한다.

## 이미 있는 일정 수집기와의 연결

[collect_bok_schedule.py](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-schedule/collect_bok_schedule.py>)와 [일정 안내](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-schedule/README.md>)가 별도로 있다. README에는 한국은행 금통위·PPI·GDP·국민소득·국제수지·통화 및 유동성과 국가데이터처 CPI 예정 일정 경로가 설명돼 있다. 일정 코드가 있다는 이유로 ECOS 실제 값 수집이 끝났다고 판단하지 않는다.

일정 관련 [migration.sql](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-schedule/migration.sql>), [migration_bop_m2.sql](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-schedule/migration_bop_m2.sql>), [migration_mods_cpi.sql](<C:/Users/KDA/Documents/ChatGPT/2차 프로젝트(air)/air-schedule/migration_mods_cpi.sql>)도 확인한다. 일정 도구의 DB 변수는 `AIR_SCHEDULE_DATABASE_URL`, 뉴스 직접 적재는 `AIR_DATABASE_URL`이며 서로 바꿔 쓰지 않는다. 일정 등록 스크립트가 있어도 현재 Windows 작업 등록·가동 여부는 별도로 확인해야 한다.

## 뉴스 재실행과 회귀 검증 명령

```powershell
Set-Location -LiteralPath 'C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)'
python -m pip install -r air-news/requirements.txt
python air-news/air_news_collect.py --source-policy air-news/newscham-policy.json --start 2022-01-01 --end 2026-12-05 --limit 20
python air-news/air_news_collect.py --source-policy air-news/gdelt-policy.json --start 2026-11-25 --end 2026-11-27 --limit 20
python -m unittest discover -s air-news -p 'test_*.py' -q
```

위 수집 명령은 로컬 저장과 `service.sql` 생성까지 한다. 권한 있는 직접 DB 연결 환경이 설정돼 있으면 `--apply-supabase`를 추가할 수 있다. 연결된 도구로 SQL을 적용했으면 해당 실행의 manifest에도 실제 영수증을 반영한다. 합성 입력의 서비스 적재는 차단돼 있다.

이전 GDELT 실제 자료만 오프라인으로 재검증하는 명령은 아래와 같다. 새 API 실수집·Supabase 적재는 하지 않는다.

```powershell
python air-news/verify_gdelt_capture.py --run air-news/data/runs/9a69c5c5-a739-41d0-adb0-35d34ea0b56e --output air-news/data/external-pilot/gdelt-offline-replay.json
```

다음 지표를 추가한 뒤에는 해당 지표의 소량 실자료와 재실행을 검증하고, 공통 코드를 수정한 범위에 맞춰 기존 뉴스·기준금리 검증이 유지되는지 확인한다. 결과 보고에는 실제 건수, 신규·중복·검토·연결, 실제 커버리지와 빠진 구간, 적재 여부, 남은 외부 차단 요인을 구분해 남긴다.
