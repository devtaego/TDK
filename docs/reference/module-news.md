# AIR 뉴스 수집·분류 파일럿

> **현재 적재 출처: 참세상 공식 API와 GDELT 메타데이터.** [외부 뉴스 실행·결과](EXTERNAL_NEWS_RESULT.md)를 먼저 읽는다. 참세상 9건을 새로 실수집·적재했고 기존 사건 근거 5건을 연결했다. 재실행은 9건 모두 중복 처리했다. GDELT는 기존 실수집 11건을 보존하고 이번 재호출의 연결 오류·HTTP 429를 기록했다. 네이버는 조회 전용이며 적재·분류 경로에 포함하지 않는다. 구매 제외로 유료 뉴스토어는 비활성 상태다.

아래는 2026-12-05 최초 한국은행 RSS 파일럿의 기록이다. 당시 **공식 보도자료** 20건의 제목·원문 링크·공개시각만 저장·분류했다. 외부 뉴스의 후속 결과와 본문 이용 범위는 위 문서에서 구분한다. ECOS의 `.env`는 뉴스 수집기에서 읽지 않는다.

## 새 PowerShell 터미널에서 실행

```powershell
Set-Location -LiteralPath 'C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)'
python -m pip install -r air-news/requirements.txt
python air-news/air_news_collect.py --source-policy air-news/source-policy.json --start 2024-07-01 --end 2026-12-05 --limit 20
python air-news/air_news_collect.py --source-policy air-news/source-policy.json --start 2024-07-01 --end 2026-12-05 --limit 20
python -m unittest discover -s air-news -p test_air_news.py -v
```

현재 Python에는 requests·DuckDB가 설치되어 있어 로컬 수집·검증 명령은 의존성 설치 없이 실행했다. 직접 PostgreSQL 적재에는 requirements의 psycopg가 추가로 필요하다.

각 실행은 `air-news/data/news.duckdb`와 `air-news/data/runs/<run_id>/`를 만든다. 디렉터리 안의 `raw_metadata.parquet`, `analysis.parquet`, `batch.json`, `manifest.json`, `service.sql`이 해당 실행의 재현 자료다. raw/analysis Parquet는 해당 시점까지의 누적 중복 제거 스냅샷이다. 실행별 새 선택 문서는 `batch.json`에 있다. 원시 RSS XML은 저장하지 않으며 응답 SHA-256만 기록한다. `analysis`에는 제목에서 추출한 값, 판정 근거, 검토 사유를 저장한다.

## Supabase에 적재

이번 실제 적재는 연결된 Supabase 도구로 생성된 `service.sql`을 실행했다. `AIR` 프로젝트 ID는 `aoltrwcziuyhdhdsztbq`이다. **현재 터미널에는 DB 연결 문자열이 설정되지 않았으며, 로컬 명령만 실행하면 Supabase 적재 완료로 표시하지 않는다.**

권한 있는 서버용 PostgreSQL 연결 문자열을 프로세스 환경의 `AIR_DATABASE_URL`로 설정한 새 터미널에서는 다음 명령으로 수집부터 적재까지 실행할 수 있다. 연결 문자열을 코드·파일·출력에 넣지 않는다. 이 직접 접속 경로는 이번 환경에서 자격증명이 없어 실접속 테스트하지 못했으며, 동일 SQL의 실제 적용은 연결 도구로 검증했다.

```powershell
python air-news/air_news_collect.py --source-policy air-news/source-policy.json --start 2024-07-01 --end 2026-12-05 --limit 20 --apply-supabase
```

이미 수집한 실행을 적재할 때는 아래처럼 실행한다. `RUN_DIRECTORY`는 수집 명령 출력의 `artifact_directory`로 바꾼다.

```powershell
python air-news/publish_batch.py --run 'RUN_DIRECTORY'
```

직접 연결이 없으면 `--sql-only`로 현재 템플릿을 반영한 SQL만 다시 만들고, 해당 파일을 연결된 Supabase SQL 도구 또는 SQL Editor에서 실행한다. SQL 적용 결과를 JSON 파일로 저장했다면 `record_service_result.py --run 'RUN_DIRECTORY' --result 'RESULT_JSON'`으로 로컬 manifest에 연결한다. 이번 실행의 `connector-result.json`, `supabase-result.json`, 최종 manifest도 저장했다.

같은 실행 ID를 재적용하면 `already_applied`로 끝난다. **실패한 실행은 감사 이력을 보존한다. 수정 후 수집 명령을 새로 실행해 새 실행 ID로 적재한다.** 실패 실행의 상태를 성공으로 덮어쓰지 않는다.

## 실제 결과와 연결 범위

| 단계 | 선택 | 새 Supabase 문서 | 기존 문서 재사용 | 기존 사건 연결 확인 | 새 근거 연결 | 새 검토 대기 |
|---|---:|---:|---:|---:|---:|---:|
| 첫 성공 적재 | 20 | 17 | 3 | 3 | 0 | 17 |
| 같은 범위 재적재 | 20 | 0 | 20 | 3 | 0 | 0 |

RSS 응답에는 검색 결과 100건이 왔고, 지정 기간에 해당하는 20건만 보관했다. 실제 결과는 UTF-8로 엄격 디코딩됐다. CP949 호환 처리는 별도 테스트로 검증했다. 서버가 pageIndex를 무시하므로 페이지 반복 요청을 하지 않는다. 최대 30건의 **유한 RSS 스냅샷**이며 전체 과거 기사 수집 완료나 누락 없는 커버리지를 주장하지 않는다. 체크포인트도 이 범위·한도·응답 해시를 기록한다. 재실행은 같은 범위를 겹쳐 읽고 문서 키로 중복을 제거한다.

3건의 연결은 **이번에 새로 생성한 연결이 아니다.** 이미 검증된 공식 문서 ID와 기존 accepted 근거를 찾아 재사용했다. 나머지 17건은 제목이 `통화정책방향(날짜)`뿐이어서 방향이 없다. 과거 금리 표에서 방향을 끌어와 기사에서 추출한 값처럼 만들지 않고 `DIRECTION_NOT_IN_METADATA` 사유로 검토 대기 처리했다.

예시:

- `11067084` → `KR:BOK:RATE_DECISION:2026-11-26`, 기존 공식 결정은 인상, 버전 `b120d15c-dab5-4830-8e11-2781d5f2bfbb`.
- `11065823` → `KR:BOK:RATE_DECISION:2026-10-22`, 기존 공식 결정은 동결, 버전 `db0527f0-dc2b-495c-9ec9-7ecb6b15458d`.
- `11064191` → `KR:BOK:RATE_DECISION:2026-08-27`, 기존 공식 결정은 인상, 버전 `8e1a626e-6101-4326-bc36-5f46e50da60a`.

`direction_basis=existing_official_evidence`는 제목 추출과 구분한다. 로컬 `official-snapshot.json`은 Supabase의 기존 금리 사건 40건과 공식 문서 식별자 3건을 읽어 만든 비밀 없는 참조 스냅샷이다. 향후 공식 자료가 추가되면 갱신해야 한다. 서비스 SQL은 이 파일의 사건 ID·수치를 그대로 믿지 않고 **현재 DB의 최신 사건 버전, 기관별 case_key, 결정일, 공식 actual/previous 사실**을 다시 조회한다. 사실이 없거나 서로 다르면 보류한다.

## 분류·보존 규칙

- 사건 코드는 기존 `MONETARY_POLICY.RATE_DECISION`, 기관 키는 `KR:BOK`를 쓴다.
- 발표 전 전망, 실제 결정 보도, 발표 후 해설, 혼합·불명확을 구분한다. 다중 기관·다중 날짜·인상/인하 혼재·금리 수치 충돌은 자동 연결하지 않는다.
- 제목의 명시 날짜 또는 실제 결정 문구에 붙은 ‘오늘’만 날짜 근거로 쓴다. 최근 회의일이나 단순 발행일을 결정일로 자동 대입하지 않는다.
- 제목에서 방향을 얻었고 같은 날짜·방향·명시된 금리가 공식 사실과 일치할 때만 연결한다. 예측 기사로 실제 결정 근거를 만들지 않는다.
- 한국은행 공식 문서 식별자가 이미 accepted 근거와 일치하는 경우에만 별도 공식 동일성 경로를 허용한다. 이 경로는 외부 언론사에 적용하지 않는다.
- 같은 원문은 provider·external_id·payload_hash로 멱등 처리한다. 다른 원문 URL·다른 provider는 같은 결정을 보도해도 별도 문서로 남는다. 제목·게시시각이 바뀌면 새 문서 버전으로 보존한다.
- `events`, `event_versions`, `event_facts`는 생성·수정하지 않는다. 기존 근거도 새 evidence_key로 중복 삽입하지 않는다.
- 기존 `source_registry`, `collection_runs`, `collection_checkpoints`, `processing_queue`, `processing_errors`, `event_review_queue`와 문서·근거 테이블을 재사용했다. 스키마 변경은 없다.
- 소스 단위 advisory lock과 트랜잭션을 사용한다. 적재 오류 시 문서·근거·검토 대기를 함께 롤백하고 실패 실행·오류를 남긴다. 성공한 실행만 체크포인트를 전진시킨다.

RSS 공개시각은 RSS가 제공한 시각이다. 기존 날짜 정밀도의 공식 사건 시각을 덮어쓰지 않으며, RSS 시각을 최초 시장 공개시각으로 승격하지 않는다.

## 외부 언론 RSS 어댑터

`--source-policy <정책 JSON>`으로 RSS 2.0 언론사 메타데이터를 같은 파이프라인에 넣을 수 있다. `source-policy.json`의 필드를 따르되 provider·publisher·source_code·source_kind(`news`)·endpoint_url·terms_url을 해당 출처 값으로 지정한다. **해당 출처의 제목·링크·공개시각 저장 및 분류가 허용됨을 확인한 뒤** `metadata_analysis_permitted: true`를 넣어야 실행된다. 이 값 자체가 이용허락을 대신하지 않는다. API 키가 필요한 네이버/유료 API나 본문 크롤러는 구현한 것으로 주장하지 않는다.

어댑터의 동일 사건·서로 다른 출처 보존, 제목 기반 결정 추출과 연결은 합성 데이터로 테스트했다. 외부 언론사 실수집·적재 검증은 이번 결과에 포함하지 않는다. 합성 fixture는 `--fixture`로 로컬 실행만 가능하며 Supabase SQL 발행을 차단한다.

## 테스트·실패 이력

`python -m unittest discover -s air-news -p test_air_news.py -v`로 규칙, 날짜·금리 충돌, 공식 문서 동일성, 두 출처 보존, 두 번 실행의 멱등성, 본문 제외, CP949, 안전하지 않은 XML 거부, 네트워크 오류 기록과 실패 커서 미전진을 검증한다.

처음 서비스 적재에서 `collection_checkpoints.last_run_status`가 생성 열인 것을 반영하지 못해 SQLSTATE `428C9`가 발생했다. 전체 적재를 롤백했고 실패 실행·오류 1건을 보존했다. 생성 열을 쓰지 않도록 고친 뒤 동일 범위의 2회 성공 적재를 확인했다. 상세 수치는 `verification-report.json`, 실제 운영 조회는 `verify_service.sql`에 있다.

ECOS는 `air-ecos/data`가 없어 `manifest.json`과 실수집 결과를 확인하지 못했다. 기존 참조 Parquet가 있다는 사실을 ECOS 검증 완료로 취급하지 않았다. 이번 작업에서 ECOS를 재실행하거나 키를 읽지 않았다.

## 출처와 이용 범위

- [한국은행 공식 RSS 안내](https://www.bok.or.kr/static/guide/portal/popup/rss_popup.html)
- [한국은행 저작권보호방침](https://www.bok.or.kr/portal/main/contents.do?menuNo=200228): 직접·심층 링크 방식과 출처 표시 범위를 적용했다. 본문 자유이용 허락으로 확대 해석하지 않았다.
- [실제 수집 RSS](https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690&searchCnd=1&searchWrd=%ED%86%B5%ED%99%94%EC%A0%95%EC%B1%85%EB%B0%A9%ED%96%A5)
