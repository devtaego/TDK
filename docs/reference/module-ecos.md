# AIR ECOS 지표 수집

## 실제 수집 완료 (2026-12-06 KST)

기존 `.env`의 `ECOS_API_KEY`로 공식 메타데이터와 39개 전국·총계 중심 계열을 실제 호출했다. 8개 사건 유형을 포함한다. 지표 정의는 `series-registry.json`에 통계표·전체 항목·주기·단위·기관·원계열/계절조정·명목/실질·비교 기준과 함께 저장한다.

| 저장소 | 기준 기간 | 관측값 |
|---|---|---:|
| `data/ecos.duckdb` | 2021-12-05~2026-12-04 | 3,594 |
| Supabase `air.economic_observations` | 2025-12-05~2026-12-04 | 693 |

수집 도중 자정이 지났지만 비교 가능한 재실행을 위해 시작할 때 정한 범위를 유지했다. 날짜 경계는 KST다. 월·분기는 **기간 종료일이 범위 안에 있는 완료 기간**을 선택한다. 기간 종료일은 실제 발표일이 아니다. 월별 요청은 2021년 12월~2026년 11월, 분기는 2021년 4분기~2026년 3분기다.

현재 실제 제공 시점은 금리 2026-12-03, CPI 11월, PPI·고용·소매판매·생산·수출입·주택가격·재고 10월, 경상수지 9월이다. 실질 GDP·성장률·민간소비는 3분기, GNI와 원계열 명목 GDP는 2분기까지다. 지표별 말단 미제공 기간은 manifest의 `unavailable_periods`, GNI 4개 계열의 3분기 명시적 NULL은 `explicit_null_periods`에 기록한다. 중간 NULL·누락은 실패한다.

전체 성공 첫 실행은 `5e02b2db-6a6c-4717-9dbd-bc754138dfff`, 같은 범위 실제 재호출은 `11728c65-7d65-42fe-8d05-0fcbdb881675`다. 재호출에서 로컬 중복 3,594·신규/수정 0, 서비스 중복 693·신규 0을 확인했다. 동일 실행 SQL 재적용은 `already_applied=true`다. 앞선 소량 시험·부분 실패 실행은 별도 기록으로 남겼다.

### 수집 계열과 공식 발표

- 기준금리: 일별 금리와 별도로 공식 결정문 PDF 40개를 실제 내려받아 회의일·수준·방향과 ECOS를 대조했다. 동결 25·인상 11·인하 4회이며 모두 일치했다. 로컬 `policy_rate_decisions`, `official_rate_decision_documents`에 저장했다.
- 물가: CPI·PPI 총지수다. 전월비·전년동월비와 지수 수준을 혼동하지 않는다.
- 고용: 취업자·실업자·실업률·고용률·경제활동참가율의 원계열·계절조정이다. 고용률은 15세 이상 기준으로 OECD 15~64세 고용률과 다르다.
- 성장: 실질 GDP·GNI 수준, 원계열 명목 GDP, 실질 GDP/GNI의 전기비·전년동기비다.
- 소비: 실질 민간소비와 전기비·전년동기비, 소매판매의 경상·불변·계절조정 지수다.
- 생산·무역: 전산업·제조업 생산, 수출·수입금액, 경상수지다. 경상수지에는 기존 일정 유형 `MACRO_RELEASE.BALANCE_OF_PAYMENTS`도 별도 매핑한다.
- 주택: 한국부동산원의 전국 주택종합·아파트 매매가격지수(2026.06=100)다. 다른 기준월 계열과 이어 붙이지 않는다.
- 재고: 제조업 생산자제품 재고지수의 원계열·계절조정이다. 원유·에너지 재고는 제외한다.

**이 관측값은 수집 당시 ECOS의 최신 스냅샷이다.** `release_stage=latest_snapshot`, `publication_time=null`을 유지한다. 값 변경은 이전 버전과 실행별 관측 이력을 보존한다. 관측 기간만으로 새 거시 사건을 만들지 않는다. 아래 원 발표문 이력과 별도로 관리한다.

최근 1년의 금리 결정문 8개만 Supabase `source_documents`·`event_evidence`에 적재해 기존 사건 8개에 연결했다. 그중 동결은 5회다. 기존 사건·버전·공식 사실은 수정하지 않았다. 기존 사실 127건의 작업 전후 해시 `3b9ad46fae05e681cb6c71783eb5db3f`가 일치했다. 다른 작업의 기존 AIR 자료는 보존하며 1년 제한은 이번 ECOS 관측값 발행에 적용한다.

### 실행과 증거

프로젝트 루트 PowerShell에서 실행한다.

```powershell
python -m pip install -r air-ecos/requirements.txt
python air-ecos/collect_indicators.py --start 2021-12-05 --end 2026-12-04 --service-start 2025-12-05
python -m unittest discover -s air-ecos -p 'test_*.py' -q
```

`--series KR_CPI_INDEX KR_GDP_QOQ`처럼 대상을 좁힐 수 있다. 결과는 `data/runs/<run_id>/`에 원본 응답 JSON·해당 실행의 Parquet·manifest·최근 1년 `service-batch.json`·`service.sql`로 저장한다. Parquet은 해당 실행 자료이며 DuckDB 누적 자료와 구분한다. API 성공 원본은 의미 검증 실패 때도 보존한다.

CLI는 로컬 저장과 SQL 생성까지 한다. 연결된 Supabase 도구로 해당 실행의 `service.sql`을 적용하고 반환값을 `supabase-result.json`에 저장한 뒤 `python air-ecos/record_service_result.py air-ecos/data/runs/<run_id>`로 영수증을 반영한다. 운영 DB에는 이미 `economic_storage.sql`과 `harden_service.sql`에 해당하는 변경을 적용했다. 최초 스키마 SQL을 다시 실행하지 않는다. 기존 `source_registry`, `collection_runs`, `processing_errors`를 재사용한다.

서버 함수 `air.sync_ecos_observations(jsonb)`는 정확한 1년 창을 재검증한다. 로컬 보관에 성공한 계열의 1년 이전 관측 버전만 정리한다. 신규 테이블은 RLS 활성화·일반 클라이언트 접근 차단 상태다. 별도 스케줄러는 등록하지 않았다.

공식 결정문 경로는 `link_rate_decisions.py` → `collect_official_releases.py` → `collect_official_releases.py --download-decisions` → `prepare_rate_pdf_service.py` 순서다. 마지막 명령은 고정 검증 범위 최근 1년의 PDF 메타데이터 발행 SQL을 만든다. PDF 본문은 로컬에 보관하며 날짜만 확인된 문서에 분 단위 시각을 추가하지 않는다.

오프라인 테스트 47개 통과. `data/collection-verification.json`은 로컬 수량·재실행·결정문 검증, `data/service-verification.json`은 실제 DB 범위·중복·기존 사실 해시 검증 결과다. 합성 수정·복원 테스트와 실제 재호출의 수정 0건은 구분한다.

`ecos_client.py`가 인증·HTTP 재시도·페이지 처리를 담당한다. 인증 URL을 경고 로그에 남길 수 있는 urllib3 자동 재시도 대신 고정 오류 메시지로 재시도하고, 429의 Retry-After를 존중한다. `.env`의 값이 프로세스 환경보다 우선하며 키·인증 URL을 로그·manifest·SQL에 넣지 않는다. `.env`는 Git·공유 ZIP에서 제외한다.

## 원 발표문·발표 회차 수집 (2026-12-06 후속)

한국은행·국가데이터처(구 통계청)·한국부동산원·관세청의 공식 게시판에서 자료를 수집했다. 530개 검색 후보 중 지역별 국제수지 5개·기업규모별 무역 2개·주택 참고자료 1개는 전국 총계 월간 발표 대상에서 제외하고 원본을 보존했다. 대상 원문은 **522개, 527회차**, 명시적으로 추출한 수치는 **1,331건**이다. 금리 결정문 40개는 이 숫자에 포함하지 않는다.

| 자료 | 대상 문서 |
|---|---:|
| GDP 속보 / 분기 국민소득 잠정 | 20 / 19 |
| 연간 국민계정·기준년 개편 | 5 (연도·단계별 10회차) |
| CPI / PPI / 고용 / 산업활동 / 주택가격 / 국제수지 | 각 60 |
| 월간 수출입 잠정·확정 | 118 |

기준 창은 **공식 발표일** 2021-12-05~2026-12-04다. 발표 대상 기간이 이보다 앞설 수 있다. Supabase 발행 창도 발표일 2025-12-05~2026-12-04이며, ECOS 스냅샷의 기간 종료일 기준과 구분한다. 발행 대상은 원문 103개·104회차·수치 248건이다. 분 단위 공개시각이 원문에 명시되고 게시일과 일치하는 71개 문서만 시각을 붙이며 나머지는 날짜 정밀도를 유지한다.

`macro_documents`, `macro_release_rounds`, `macro_release_facts`, `macro_reconciliations`에 원문·회차·발표값·현재 ECOS 대조를 분리한다. HTML/PDF는 SHA-256 파일명으로 `data/official-macro/raw/`에 저장한다. PDF 숫자가 글자 형태로 제공되지 않는 일부 회차는 같은 공식 페이지의 수치로 보완하고 HTML 해시를 추출 근거에 기록한다. 재생성할 수 있는 추출 결과만 트랜잭션 안에서 다시 계산하며 원본과 기존 AIR 사실은 보존한다.

GDP 속보·분기 잠정·연간 확정은 별도 회차다. 연간 자료의 `종전/수정` 표에서는 명시된 수정 열만 읽는다. **2024년 기준년 개편 자료는 분기 수치를 ECOS로 안내하고 있어, 2022년 확정·2023년 잠정의 당시 분기값을 이 원문으로 복원할 수 없다.** 이 두 회차는 값 미추출로 남긴다. 현재 ECOS 값을 당시 발표값으로 바꾸어 넣지 않는다. 개별 발표문은 지금 공개된 사본이므로, 과거에 덮어쓴 판본의 최초 내용을 보장하지 않는다.

1,331건은 주요 수치의 추출 결과이며 보고서의 모든 표·39개 계열 전체의 최초 발표값 복원을 뜻하지 않는다. 일부 원문은 지수의 기준연도가 다르다. 발표 증감률과 현재 지수에서 계산한 비율의 차이에는 개정 외에 지수 반올림도 영향을 준다. `differs_from_current_snapshot`을 오류 또는 개정의 확증으로 처리하지 않는다. 차이·단위 불일치·비교 기준기간 미확보는 모두 별도 상태로 남긴다. 원유·에너지 재고는 포함하지 않는다.

```powershell
python -m pip install --target air-ecos/.vendor -r air-ecos/vendor-requirements.txt
python air-ecos/collect_official_releases.py --macro-discover
python air-ecos/collect_official_releases.py --macro-download
python air-ecos/parse_release_vintages.py
python air-ecos/prepare_macro_service.py
python air-ecos/verify_macro_archive.py
```

DuckDB 파일을 읽고 쓰는 명령은 각각 완료된 뒤 순서대로 실행한다. `--families GDP CPI`·`--limit 1`로 범위를 제한한다. 기본값은 이미 실제 수집한 원본을 재사용하는 캐시 재처리이며, `--refresh`는 네트워크로 다시 받는다. 한국부동산원은 공식 공개 문서 뷰어의 원본 내려받기 경로를 따른다. 원문 복사 제한 또는 서버 접근 거부가 있으면 실패로 남긴다.

`data/official-macro/service.sql`은 연결된 Supabase 도구로 적용한다. 운영 DB에는 `official_release_storage.sql`에 해당하는 변경을 적용했다. `air.economic_release_rounds`, `air.economic_release_values`는 RLS 활성화·일반 클라이언트 접근 차단 상태다. 원 발표값은 기존 사건 사실에 덮어쓰지 않고 별도 보관한다. `archive-verification.json`, `value-verification.json`, `service-verification.json`, 실행별 `run-*.json`과 서비스 영수증이 검증 근거다.

실제 서비스 실행은 `9b6ce102-eedf-46b3-8566-c86601a2f97f`다. 동일 실행 재적용은 `already_applied=true`, 동일 자료의 별도 실행 `22cca30d-7aa4-4e55-9520-897d4e470122`는 신규 문서·회차·수치 모두 0이었다. 전체 캐시 재처리 `1f85ca37-6c17-45bb-ad2c-dac64b71f595`는 중복 522·오류 0, 최신 GDP 실제 재요청 `76810efd-42c4-4cf9-9082-d16a3678a513`는 HTTP 2회·중복 1·신규 0이었다. DB 검증에서 1년 범위 밖 회차 0·계약 위반 거부·기존 사건 131개·사실 127개와 원래 사실 해시 일치를 확인했다. 서비스 SQL·영수증 재적용은 새 적재로 계산하지 않는다.

## 중요 지표의 5년 발표 시각 정리 (2026-12-06 후속)

고정 수집 범위는 2021-12-05~2026-12-04(KST), 서비스 범위는 2025-12-05~2026-12-04다. `priority_release_times.py`가 공식 PDF·HTML·HWPX·HWP에 명시된 공표·보도·엠바고 시각을 읽고, 기준금리 결정은 사용자가 지정한 **연합뉴스 결정 속보·1보의 최초 송고 시각**으로 보완한다.

| 대상 | 회차 및 확인 상태 |
|---|---|
| 기준금리 결정 | 40/40회 연합뉴스 1보 최초 송고 시각 확인. 동결 25·인상 11·인하 4 |
| CPI | 60/60회 공식 원문 시각 확인 |
| GDP 속보 | 20/20회 공식 원문 시각 확인 |
| 월간 수출입 최초 발표 | 59/60회 원문 및 시각 확인. 2026년 7월 최초 회차 미확보 |
| 별도 수출입 상세 보고서 | 2026년 7월 자료의 2026-08-01 11:00 확인. 후속 상세 자료로 분류해 최초 발표창에서 제외 |

로컬 기록 180개 중 공식 원문 시각 140개·연합뉴스 송고 대용시각 40개다. 최초 발표 반응창용 분류는 179개다. 금리 시각은 `time_kind=yonhap_first_bulletin_proxy`, `time_precision=second`, `verification_status=verified_yonhap_publication_proxy`로 구분한다. 초 단위는 언론사 HTML에 명시된 `article:published_time`의 정밀도이며 시장 도착 지연을 측정한 값은 아니다. `first_public_posting_proven=false`를 유지한다. 한국은행의 실제 배포 시각 또는 시장 전체의 절대 최초 인지 시각을 증명하지 않는다. 기존 19회의 공식 RSS pubDate는 참고 메타데이터로 보존한다.

`yonhap_rate_times.py`는 날짜별 공개 기사 목록과 발견한 원문 링크에서 제목·최초 송고·수정 시각 등의 메타데이터만 수집한다. 1보가 목록에 없는 경우 발견한 2보의 인접 기사 식별자를 최대 4개 확인하고, 공개 검색에서 찾은 링크도 보완한다. 기사 번호로 시각을 추정하지 않으며 모든 후보를 원문에서 검증한다. 금리 기사 본문·이미지는 보관하지 않는다. 제목 또는 부제의 결정 금리와 방향을 공식 결정문 40개와 대조하고, 기사 ID 날짜·최초 송고일·화면 시각을 교차 확인한다. 전망·종합·2보·기자간담회·수정 시각은 채택하지 않는다. 채택 기준은 확인한 후보 중 최초 송고가 가장 빠른 유효 속보·1보다. 누락 근거가 있으면 NULL을 유지한다. 현재 40개는 모두 1보다.

예를 들어 2022-01-14는 09:39:28, 2022-04-14는 09:47:45, 2026-11-26은 09:50:06(KST)이다. 첫째 기사 URL은 [연합뉴스 2022-01-14 1보](https://www.yna.co.kr/view/AKR20220114044800002)다. 송고와 수정은 각각 보존하며 수정 시각으로 대체하지 않는다. 원문 HTML의 SHA-256과 추출 메타데이터 증거 파일의 SHA-256을 구별한다. 40회별 결과는 `data/release-times/yonhap/rate-times.json`, 증거 파일은 `yonhap/evidence/`에 있다. 원본 HTML 본문은 저장하지 않으므로 HTML 해시는 수집 당시 응답을 식별하고, 로컬 재검증은 증거 파일과 공식 결정문으로 수행한다.

**게시일과 발표 시각을 분리했다.** 수출입 25개·CPI 1개는 게시판 날짜와 원문 발표일이 다르다. `board_date`는 보존하고 `release_at_kst/utc`를 따로 저장한다. CPI 연말 발표는 달력상 말일보다 1~2일 빠를 수 있다. 기존 `source_documents`의 날짜·시각과 `event_facts.available_at`은 변경하지 않았으므로 후속 분석은 `priority_release_times` 및 `air.economic_release_times`를 사용한다.

DuckDB에는 5년 기록과 이전 버전을 보존했다. 최근 1년 Supabase 기록은 36개(공식 시각 28·금리 송고 대용시각 8), 최초 발표창용은 35개다. 규칙 v2 도입으로 36개 기록의 규칙·근거를 갱신했으며 이 중 시각이 새로 채워진 것은 금리 8개다. 최초 적용 실행은 `c2d9e359-0fc5-437d-94e1-0d7d873f724e`이고, 같은 실행 재적용은 `already_applied=true`다. 동일 자료의 별도 실행 `5ec195d4-3a02-47ce-83bd-c2db3953ac84`는 중복 36·신규/수정 0이다. 이전 v1 영수증은 당시 결과로 보존하고, 현재 v2 영수증은 `yonhap-supabase-result.json`, `yonhap-supabase-replay.json`, `yonhap-supabase-same-data.json`이다.

오프라인 테스트 **71개 통과**. 최초 송고/수정 구분, 금리·방향·날짜 불일치, 전망·종합·2보 제외, 부제의 금리, 언론사 및 시간대 검증을 포함한다. 로컬 원본 및 증거 파일 263개 해시·기록 해시·UTC/KST·기간 정합성 검증을 통과했다. 전체 로컬 재처리는 중복 180·신규/변경 0이며 연합뉴스 캐시 재처리는 요청 0·오류 0이다. 최초 탐색에서 2026-11-26 날짜별 기사 목록 2개는 HTTP 오류였지만 별도로 찾은 정상 1보 원문으로 해당 회차를 확인했다. 실패 경로는 캐시에 기록하고 `--refresh`에서만 재시도한다.

실제 DB에서 5년 서비스 창·범위 밖 기록·RSS 오용·송고 시각 변조·다른 언론사·다른 지표 유형·공식 시각으로 위장한 뉴스·시장 최초 인지 주장 등 잘못된 입력 8종을 거부했다. RLS 활성화 및 일반 클라이언트 접근 차단을 확인했다. 기존 관측값 693·발표값 248·공식 사실 127개와 사실 해시 `3b9ad46fae05e681cb6c71783eb5db3f`는 유지됐다. 검증 결과는 `verification.json`, `yonhap-service-verification.json`이다.

```powershell
python air-ecos/collect_official_releases.py --yonhap-times
python air-ecos/collect_official_releases.py --priority-times
python air-ecos/verify_release_times.py
python air-ecos/prepare_release_time_service.py
python -m unittest discover -s air-ecos -p 'test_*.py'
```

명령은 순차 실행한다. `--yonhap-times --refresh`는 메타데이터를 다시 요청한다. 운영 DB에는 최초 `priority_release_time_storage.sql` 및 후속 `yonhap_release_time_storage.sql`에 해당하는 변경을 반영했다. 기존 테이블 생성 SQL을 다시 실행하지 않는다. 생성된 `data/release-times/service.sql`을 연결된 Supabase 도구로 적용하고 영수증을 보관한다. 팀 공유용 `reports/AIR-ECOS-수집-검증-결과-2026-12-06.docx`는 발표 시각, 연합뉴스 1보 기준, 71개 테스트 및 최신 적재 검증을 반영한 10쪽 보완판으로 갱신했다.

## 기존 기준금리 전용 경로

기간은 2021-12-05~2026-12-04(KST)다. 한국은행 연도별 회의자료와 기준금리 변경표의 공개 사실을 재구성했다. reference 디렉터리의 일별 행은 변경일 사이에 직전 금리를 이어 붙인 자료이며 ECOS API 응답과 구별된다.

Windows PowerShell에서 Python 환경에 duckdb와 requests를 준비해 실행한다.
```powershell
python air_ecos_collect.py --output data
```
발급한 키를 현재 사용자 ECOS_API_KEY 환경변수로 설정한다. 파일 또는 명령줄 인수에 키를 넣지 않는다. 인증 호출은 원본 응답을 JSON으로 저장하고 일별 전체 커버리지, 중복, 공식 변경표와의 값 일치를 검사한 뒤 Parquet을 저장한다. 요청 마지막 날짜만 응답에 없으면 검증된 날짜까지 발행하고 manifest에 요청 종료일·누락 날짜·실제 종료일을 기록한다. 중간 날짜 누락이나 값 불일치는 발행하지 않는다. 고정 구간은 --start, --end로 좁힐 수 있다. 같은 응답은 동일 결과 경로를 사용한다. 새 회차까지 확장할 때는 공식 회의 목록과 변경표가 포함된 bok-reference.json 스냅샷을 갱신해야 한다. 스케줄러 설치는 포함되지 않는다.

독립 재구성 자료만 생성하려면 `python air_ecos_collect.py --reference-only --output reference`를 실행한다. 원본 JSON 응답은 실제 인증 호출을 완료한 경우에만 생성된다. 회의일만 확인한 자료에는 분 단위 발표시각을 붙이지 않는다.

환경변수 없이 한 번 실행하려면 `python air_ecos_collect.py --prompt-key --output data`를 사용한다. 키는 화면에 표시하지 않고 입력받으며 저장하지 않는다.

PC에서 반복 실행하려면 스크립트 옆 로컬 .env 파일에 ECOS_API_KEY=키 형식으로 한 번 저장한다. 이후 --prompt-key 없이 실행한다. .env의 값은 기존 환경변수보다 우선한다. .env는 Git 또는 공유 ZIP에 넣지 않는다.

