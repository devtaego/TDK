# 07. 미완료와 결정 대기

기준: 2026-12-06 (KST)

## A. 지금 막혀 있는 것 (이것부터 풀어야 다음이 안 막힌다)

| # | 항목 | 막는 것 | 필요한 작업 |
|---|---|---|---|
| A1 | ~~섹터 분류 이력 없음~~ **해결** | — | `(시장, 업종명) → 지수코드` 매핑을 `shared/universe/sector_index_map.json` 에 고정하고 적재했다 (2026-12-06). 업종 entity 45 / 종목 2,782 / 분류 2,680. 거래소 99.1%, 코스닥 95.5% 매칭. **과거 분류는 소급하지 않는다** — `valid_from` 을 스냅샷 날짜로 둔다 |
| A2 | ~~사건 중요도가 종목까지 못 내려온다~~ **해결** | — | 사슬 완성 (2026-12-06): family → `type_code` 매핑(A안) → 프로필 3,240행 발행 → `event_instrument_impacts` 8,040행. 질의는 `db/queries/instrument_impact.sql` |
| A10 | ~~사건에서 발표 family 를 찾을 경로가 없다~~ **해결** | — | `events.case_key` 의 3번째 세그먼트가 지표이고 그것이 family 다 (`KR:BOK:PPI:2026-11:preliminary` → PPI). 제목 파싱도 마이그레이션도 필요 없었다. 정본은 `flows/02-calendar-sync/schedule_family.py`, 소비는 `db/queries/instrument_impact.sql`. 수집기가 모르는 지표를 내면 **수집이 멈춘다** |
| A11 | ~~결합 중요도의 2/3이 측정 근거 없는 달력 값이다~~ **정렬로 해결** | — | 1차 필터 `estimate_status='ready'`, 2차 정렬 `relative_reaction` 내림차순으로 확정 (2026-12-06). 결합 별점은 표시용으로만 쓴다 → [05-alerting.md](05-alerting.md) |
| A12 | **일정 수집기가 6개 family 만 만든다** | 반응 분석의 절반이 사건과 안 이어짐 | 반응 분석은 12 family 를 재는데 일정은 RATE·PPI·CPI·GDP·GNI·BOP 만 수집한다. NATIONAL_ACCOUNTS·LABOR·INDUSTRY·TRADE·TRADE_FINAL·TRADE_DETAIL·HOUSING 은 일정이 없어 그 발표가 사건으로 들어오지 않는다. 고용동향·산업활동·수출입·주택 일정을 수집기에 더해야 한다 |
| A9 | ~~`horizon_days=2` 를 서비스 테이블이 못 받는다~~ **해결** | — | 마이그레이션 14 로 `'2d'` 를 추가했다 (2026-12-06). `event_sector_impact_profiles` 와 `event_instrument_impacts` 양쪽 — 복합 외래키로 묶여 있어 한쪽만 늘리면 2일 프로필을 참조할 수 없다 |
| A3 | ~~알림 테이블 4개 미생성~~ **해결** | — | 마이그레이션 13으로 5개 적용 (2026-12-06). D1·D2는 아직 미정이나 `param_version` 이 키에 있어 기준 변경이 기존 행을 오염시키지 않는다 |
| ~~A4~~ | 관심종목 테이블 | 흐름 5의 대상 절반 | **운영 DB에 적용 완료** (2026-12-06, `db/migrations/12_watchlists.sql`). 우선순위 규칙은 여전히 미정 (D10) |
| A13 | **이상치 작업 스케줄러 미등록 (사용자 PC, 2026-12-08)** | 종가 판정(흐름 5)·장중 판정(흐름 6)이 자동으로 안 돈다 | PC 에서 `flows/06-anomaly-intraday/register_intraday_tasks.ps1` 실행 → `AIR-Intraday-Baseline`(05:30), `AIR-Intraday-Realtime`(평일 08:45), `AIR-Close-Judge`(평일 21:30). **종가 판정은 일봉·5분봉 갱신(`shared/market-data/11_kiwoom_daily_update.py`, 20:10 이후) 다음에 돌아야 한다.** 11 이 끝나는 시각을 확인해 `-CloseAt` 을 그 뒤로 둔다. **단 22:30 밤 브리핑 전이어야 한다** — 종가 판정은 밤 브리핑에만 들어간다 (2026-12-08). 11 은 이 스크립트가 등록하지 않는다 (지금 사용자 PC 에서 따로 돈다) |
| A5 | **포트폴리오·계좌 미연동** (0건) | 흐름 4·5 전체 | 계좌 연동 경로 결정 |
| A6 | ~~KIND `결산실적공시예고` 를 일정으로 변환~~ **수집기 완료** | — | `shared/disclosure/collect_disclosure_schedule.py`. 실측 30건 전부 성공(커버리지 100%). LLM 불필요. 남은 것은 `events` 적재 — `source_documents`·`event_evidence` 와 함께 넣어야 한다 |
| A7 | **예정 시각 트리거 없음** | 흐름 3 | 스케줄러 + 발표 직전 폴링 |
| ~~A8~~ | 거래일 캘린더 | - | **만들었다** (`shared/universe/trading_calendar.py`). 과거·당일만 쓴다. `holidays.json` 은 2026-12-08 채웠다 (흐름 7 브리핑이 씀, 2026 확정·2027 추정) |

## B. 분석 코드가 미완인 것

| 항목 | 상태 | 다음 |
|---|---|---|
| 이상치 파라미터 | 격자 탐색은 끝났고 N=60, k_on=3.0, k_off=1.5, 쿨다운 0을 골랐다. **확정 전** | 선택 구간을 옮겨도 같은 조합이 나오는지 확인 |
| 클린 데이터 전후 차이 | 보고서 2종에서 선택 구간 알림 수가 257 → 252로 달라졌다 | 차이 원인 설명, `run_validation` 재실행 결과 확정 |
| 한투식 비교 | 원수익률 기준만 비교했다. 불공정 비교다 | 한투식에도 초과수익률을 적용해 다시 비교 |
| 선택 규칙 범위 | 월 알림 중앙값 0.5~2.0은 **잠정값** | 근거 보강 |
| 전 종목 확장 | 파일럿 10종목만 | 유니버스 적용 후 종목군별 재검증. 파이썬 루프가 느려지면 벡터화 검토 |
| ~~`daily_check.py` 검증 모드~~ | **실행 완료 (2026-12-06).** 30일 표본에서 일별 판정 10건 = 검증 결과 10건, **일치** | - |
| ~~업종 반응 별점 (`stars`)~~ | **폐기 (2026-12-08).** 반응성으로 별점을 매기지 않는다 (공시·거시 공통). 배율이 경계(1.2·1.5)를 넘나들며 계산 방식만 바뀌어도 별이 바뀌었다. 마이그레이션 23 **운영 적용 (12-08 10:17)**, `reaction-profile-v1` 발행은 아직 | `publish_sector_impact.py` → 앱(TDK)·흐름 7 이 배율을 읽게 |
| 발표 중복 통제 | 네 지표(CPI·GDP속보·수출입·금리) 사이 중복만 확인. 수출입 2일 구간 59회 중 47회가 중복 | 다른 국내 지표, 미국 발표, 기업 공시까지 캘린더 확장 |
| 2일 구간 단독 영향 | `without_other_priority_in_window` 결과를 확인 안 함 | 저장된 값으로 비교 |
| 기업 직접 반응 | 설계만. 표본 없음 | 실적·가이던스 발표 기업 자체 반응 표본 구축 |
| 시장조정 잔차 해석 | 단일 시장모형의 잔차다. 지수가 해당 업종을 포함해 공통 반응 일부가 제거된다 | 자체 반응과 항상 같이 본다 |
| 충격 지속성 (LP·SVAR), 규제 효과 (RDD) | 추후 항목 | 표본 확보 후 |
| 컨센서스·서프라이즈 | 범위에서 제외 | 수집 난이도 검토 후 재결정 |
| ~~장중 변동성 곡선~~ | **산출 완료 (2026-12-07).** 흐름 6 완성본 `flows/06-anomaly-intraday/prototype/` (`per_bar.csv`, `thresholds.json`) | 5분봉이 1년 더 쌓이면 기준값 재보정 |
| 생존 편향 | 상장폐지 종목 미포함. `ka10099`가 현재 상장분만 준다고 판단 | 폐지 종목 코드 하나로 최종 확인 |

## C. 데이터 품질 미확정

| 항목 | 상태 |
|---|---|
| 이상치 원인 미확정 6종목 | 와이즈넛, 케이아이이, 한중엔시에스는 원인 불명. 진코스텍·빅웨이브로보틱스·에이에프더블류는 추정만 → [06-anomaly-rules.md](06-anomaly-rules.md) |
| 권리 사건 미수정 의심 | 530061, 520092, 500029 (2026-02-02 −60% 내외) |
| 2026-03-05 코스피 지수 | 파일 +9.6%, 일부 기사 +12%. 재확인 필요 (다른 날짜는 뉴스와 일치) |
| ETF·ETN 정확 판정 | `kind` 필드 저장본 확인 필요 |
| 5분봉 구성 | "코스피만" 결정과 달리 코스닥 4종목(028300, 196170, 247540, 263750)과 ETF·ETN이 섞여 있다. 필터 기준 미정 |
| 5분봉 시각 라벨 | 봉 시작/종료 시각 중 무엇인지 미확정. 현재 증거는 시작 시각에 더 맞음 |
| 15:35 라벨 봉 | 거래 성격 미확인 |
| 코스닥 5분봉 | 2026-09-14 이후 정규장 종가 소스. 없어서 코스닥 2,107종목이 그 뒤 판정 보류. 키움 약 1년치 소급 가능 |
| DART 웹 공시 시각 | 최근 1년 수집 중 (사용자 PC). 끝나면 `analysis-data/duckdb/dart_web_time.duckdb` 를 교체한다 (지금은 KIND 시드 + 웹 시험 11일 임시본). 교체 후 섹터 반응(`analyze_sectors.py`) 재분석. 3년·5년 확장 여부 미정. 정본은 DuckDB 2.0.1 형식 |
| 일봉 vs 5분봉 합계 | 거래량이 약 0.6% 차이 (약 15만 주) |
| `market.duckdb` 버전 | DuckDB 1.6.0.dev214 에서 열리는 것을 확인했다. 안정판에서는 안 열린다. **전달하지 않는다.** 2026-12-07 부터 아무 코드도 읽지 않는다 (시세 원천은 `parquet/prices` 하나, `06` 점검도 parquet 직접 조회, `05`·`09` 의 DB 적재는 `KIWOOM_DUCKDB=1` 선택) → `docs/02-data-placement.md` |
| 2026년 7월 월간 수출입 최초 발표 | 자료 미확보 |
| 2022 확정·2023 잠정 분기 당시값 | 국민계정 기준년 개편으로 복원 불가 |
| `source_documents` 308 vs `event_evidence` 140 | 연결되지 않은 문서가 있다. 검토 필요 |

## D. 결정 대기 (사람이 정해야 함)

> D5는 2026-12-06에 확정됐다. 데이터 배치 결정은 [02-data-placement.md](02-data-placement.md)를 따른다.

| # | 결정 | 선택지 | 비고 |
|---|---|---|---|
| ~~D1~~ | ~~우선순위가 발송을 막는가~~ | **2단계로 확정 (2026-12-06)**: 우선순위로 1차 필터 → 남은 것을 개수 상한으로 2차 제한 | 기준값과 `unscored` 처리는 미정 → [05-alerting.md](05-alerting.md) |
| D2 | **히스테리시스** | 기준값(`k_on`, `k_off`, 쿨다운)과 상태 단위 둘 다 | **기준 산정 중. 미정.** 흐름만 문서에 적었다 → [05-alerting.md](05-alerting.md) |
| D3 | **이상치를 사건으로 만들 것인가** | (a) `MARKET_OBSERVATION` 사건화 → 기존 발송 경로 재사용 (b) 별도 신호·발송 경로 | → [05-alerting.md](05-alerting.md) |
| D4 | **보유 ETF 알림** | 포함 / 제외 | 현재 분석 규칙은 ETF·ETN을 제외한다. 포함하면 지수 대비 기준을 따로 정해야 한다 |
| ~~D5~~ | ~~시세를 Supabase에 넣을 것인가~~ | **(a) 배치에서 판정, 결과만 — 2026-12-06 확정** | 데이터 배치 결정 전체가 확정됐다. 남은 구현 3개 → [02-data-placement.md](02-data-placement.md) 적용 상태 |
| D6 | **포트폴리오 보존기간** | 30일 / 더 길게 | 금융 데이터 보존 의무 확인 필요. **법적 확인 사항** |
| D7 | **키움 종목 목록 공개 범위** | 저장소 포함 / 드라이브만 | 현재 드라이브에만 둠 |
| D8 | **배치 실행 환경** | 사용자 PC Windows 작업 / 서버 | 운영으로 가려면 서버 필요 |
| D9 | **LLM 분류 도입 범위** | 어느 유형에 쓸 것인가 | 현재 뉴스 분류는 전부 규칙 기반. 프로토타입만 있다 |
| D10 | **관심종목 우선순위 규칙** | `z` 크기 / 추가 순서 / 사용자 지정 | 평가금이 없어 기존 산식이 안 돈다. 테이블 DDL은 작성됨 |
| ~~D11~~ | ~~경로 처리 정리 범위~~ | **(a) `dev-handoff`만 — 확정 (2026-12-06)** | 원본은 건드리지 않는다. 사본이 갈라지는 것은 감수한다. F절 참조 |

## E. 운영 미확인

| 항목 | 상태 |
|---|---|
| Windows 예약 작업 `AIR-BOK-Schedule` (07:00·17:00) | 등록됨. 수집기 갱신 이후 실제 실행·DB 반영 로그 확인이 남아 있다 |
| 반응 결과 적재 영수증 | 배치 246개 중 영수증은 50개(index 0~49)까지만 있다. 시도 6,551 / 삽입 6,548 → **3건 미삽입 사유 미확인.** 단 DB 현재 건수는 매니페스트 목표와 일치한다 |
| 직접 DB 연결 (`AIR_DATABASE_URL`) | 자격증명 없어 실접속 미검증. 같은 SQL을 연결 도구로 검증했다 |
| 뉴스 상시 스케줄러 | 미배포 |
| GDELT | 2026-11-25~27 자료만 실제 확보. 이후 429·연결 오류 |
| 참세상 | 검색 29건 중 관련 9건. 완전한 과거 아카이브가 아니다 |
| 검토 대기 큐 | 참세상 4건(결정일 불명확), GDELT 11건(발행시각 없음) |
| 보존 정책 아카이브 | **코드 없음.** 정책만 문서에 있다 → [02-data-placement.md](02-data-placement.md). 대상 테이블 일부가 아직 없어서 그것부터 만들어야 한다 |
| 실시간 시세 연결 | **아직 연결하지 않았다.** 흐름 6의 전제다 → [08-missing-components.md](08-missing-components.md) 11번 |
| 정정 자동 처리 | 매칭 코드는 만들었다 (`shared/disclosure/link_corrections.py`). **재발송 판단 기준은 없다** |
| ~~`air-supabase-v2-ingestion.sql`~~ | **원본을 찾아 `db/migrations/01_ingestion.sql`로 넣었다 (2026-12-06).** 자리 비어 있지 않다 |


## F-0. 알아 둘 코드 제약

| 항목 | 내용 |
|---|---|
| Python 버전 | **3.10 이상이면 된다.** `official_release_archive.py` 가 3.12 전용 f-string을 쓰고 있어 3.10 호환으로 바꿨다 (동작 동일). 저장소 전체가 3.10에서 파싱된다 |
| ECOS 코드는 한 폴더 | 지표 수집과 발표 자료 수집이 서로를 import 한다. 둘 다 `shared/ecos` 에 있다. **흐름별로 쪼개면 import 가 끊긴다.** 흐름 3 폴더에는 README만 있다 |
| `analysis/event-reaction` → `shared/ecos` | `full_ecos_calendar.py` 가 `priority_release_times` 를 쓴다. 파일 맨 위에서 `sys.path` 에 `shared/ecos` 를 넣는다 |
| `newstore_api` | 유료라 비활성이지만 `air_news_collect.py` 가 최상위에서 import 한다. 파일을 빼면 흐름 1 전체가 안 돈다 |
| `psycopg` | 흐름 1·2 에서 DB 직접 적재에만 쓴다. 함수 안에서 import 하므로 설치 안 해도 수집은 돈다 |
| 네이버 키 | `.env` 에 항목은 있으나 **값이 비어 있다**(원본부터). 조회 전용이라 다른 기능에 영향 없다 |
| 경로는 대부분 환경변수 | `AIR_DATA_ROOT`, `AIR_EVIDENCE_ROOT`, `AIR_DUCKDB_ROOT`. 설정 안 하면 조용히 넘어가지 않고 메시지와 함께 멈춘다. **예외는 F-2** |

## F-1. 2026-12-06 점검에서 고친 것

README만 보고 돌려 보는 검증을 하다가 찾은 것들이다. **대부분 구조 개편 과정에서 생긴 파손이다.**

| 문제 | 영향 | 조치 |
|---|---|---|
| `newstore_api.py` 를 저장소에서 뺐다 | `air_news_collect.py` 가 최상위에서 import → **흐름 1 전체 실행 불가** | 복구 |
| ECOS 코드를 `flows/03` 과 `shared/ecos-indicators` 로 쪼갰다 | 세 폴더가 서로를 import → **흐름 3·ECOS·반응 분석 테스트 전부 실행 불가** | `shared/ecos` 한 폴더로 합침 |
| 뉴스 정책 JSON 을 `policy/` 하위로 옮겼다 | 테스트가 평면 경로를 본다 → 뉴스 테스트 6개 실패 | 평면으로 되돌림 |
| `requirements.txt` 가 7개 폴더에 없었다 | 무엇을 설치할지 알 수 없다 | 추가 |
| `AIR_EVIDENCE_ROOT` 가 가리킬 데이터가 드라이브에 없었다 | 반응 분석 실행 불가 | `analysis-data/evidence/` 로 26MB 복사 (JSON 385개 + parquet 11개) |
| `build_calendar` 가 옛 폴더 배치를 하드코딩 (`HERE.parent/'air-ecos/data'`) | 반응 분석 테스트 실패 | `AIR_EVIDENCE_ROOT` 사용 |
| `official_release_archive.py` 가 3.12 전용 문법 | 3.10/3.11 에서 그 파일과 그걸 import 하는 테스트 4개 실행 불가. **원본부터 그랬다** | 3.10 호환으로 수정 (동작 동일) |
| 정정 사슬 규칙이 서로 다른 건을 뒤섞었다 | 자동 연결 85%가 잘못된 대상을 가리킬 수 있었다 | 원공시가 하나로 정해질 때만 잇도록 수정 |
| `shared/market-data` 세 스크립트가 `AIR_DATA_ROOT` 를 안 봤다 | 일봉 갱신·클린 생성이 판정과 **다른 폴더**에 읽고 써서 조용히 어긋남 | `data_root()` 추가. 클린 파일을 다시 만들어 드라이브 제공본과 행·컬럼·종목 수가 일치함을 확인 |
| 참조 CSV 3개가 드라이브에 없었다 | 클린 파일 재생성 불가 | `analysis-data/parquet/prices/` 로 복사 |
| `--verify-eval` 이 선행 단계 없이 실패했다 | 무엇을 먼저 돌려야 하는지 알 수 없었다 | `run_validation.py` 를 먼저 돌리라는 안내 추가 |

## F-2. 2026-12-07 README 검토에서 찾은 것

README 를 코드·`analysis-data` 와 대조하다가 찾은 것들이다.

| 문제 | 영향 | 조치 |
|---|---|---|
| `test_full_ecos` 테스트 1개 에러 (`macro_and_disclosure_isolated 열이 없다`) | 섹터 공시 반영 커밋 이후 테스트가 손으로 만든 관측치에 새 열이 없었다. README 의 "전부 통과"가 거짓이었다 | 테스트 관측치에 열 추가 (시장지수라 `ecos_isolated` 와 같은 값). 6개 폴더 256개 전부 통과 확인 |
| 테스트 수 221 → 실제 256 | README 숫자가 낡았고 `ops` 15개는 실행 명령에서 빠져 있었다 | README 숫자와 명령 수정 |
| ~~`prepare_storage.py` 를 받는 쪽에서 돌릴 수 없다~~ **해결 (가안)** | 저장소 안 `analysis/event-reaction/data/`(git 제외)를 `__file__` 기준으로 읽었고, `analysis-data` 에는 json 이 없었다. 게다가 `analysis-data` 사본(12-06, 별점 열 있음)과 로컬 사본(12-07 재분석, 별점 열 없음)이 서로 다른 쪽으로 갈라져 있었다 | 반응 분석 스크립트 15개가 `AIR_REACTION_ROOT` 를 읽도록 바꿨다 (`reaction_paths.py`. `air_paths` 이름은 `shared/ecos` 것과 겹쳐서 피했다). 12-07 재분석본 전체(json·보고서·임계치 csv 포함 496개)를 `analysis-data/parquet/reaction/data` 로 옮기고 별점 열을 다시 적용했다. 새 코호트(`without_macro_and_disclosure_in_window`)는 최종 결과 묶음으로 확정됐으므로 발행에 넣는다 — 관측 122,544 / 프로필 26,496 / 서비스 프로필 8,832 로 고정 검사 값을 바꿨다. 운영 DB 코호트 제약은 `db/migrations/19_cohort_disclosure.sql` 로 넓혔다 (2026-12-07 적용). `load_storage.py` 로 운영 DB 적재·서버 검증 완료 (2026-12-07 18:20, 배치 262 / 검증 9항목 통과). 결합 별점 발행은 `publish_sector_impact.py` 로 자동화했다 (12-06 수동 발행 3,240행 재현 확인, 테스트 4개). 운영 발행 완료 (2026-12-07 19:11, 발행 실행 `701f871d…`, 4,320행 / 새 코호트 1일 540행 중 점수 450). 기존 종목 영향은 `instrument_impact.sql` 을 갱신 방식(`do update`, 바뀐 행만)으로 바꾸고 `publish_sector_impact.py` 4단계에서 이미 계산된 사건 전부에 다시 돌리게 했다. 운영 반영 완료 (2026-12-07 19:22, 8,040행 / 사건 3건, `stale_profile`=0) |
| ~~`05_kiwoom_history_duckdb.py` 적재가 `min5_bars` 를 비운다~~ **해결** | `DELETE FROM min5_bars` 뒤 `shared/data/raw/hist_min5`(`__file__` 기준, `AIR_DATA_ROOT` 아님) 파일로만 다시 채웠다. 일부 종목만 받은 상태에서 원본 DB를 가리키면 5분봉이 그 종목만 남았다. 또 05만 `AIR_DATA_ROOT` 를 안 봐서 05로 받은 신규 종목이 11·10·흐름 5·6 에 보이지 않았다 | 05 가 09·10·11 과 같은 `data_root()` 를 쓴다. 5분봉 적재를 (종목, venue) 단위 교체로 바꿨다 (한 트랜잭션). 옛 스키마 테이블에 행이 있으면 `DROP` 하지 않고 멈춘다. 3종목 DB + 1종목 파일로 시험: 1종목만 교체, 2종목 유지 |
| DART 건수 913,067 → 1,230,244 | 2022-06~2023-11 보충분(317,177건)이 README·docs 에 반영되지 않았다 | README, `docs/02`, `shared/disclosure/README.md` 수정 |
| "나머지 4개"라면서 표는 3개 | `news.duckdb` 가 빠져 있었다. 뉴스 흐름은 범위에서 빠져 이 저장소에 읽는 코드가 없다 | README 표에 추가 |
| 흐름 2 "공시 일정 미구현" vs "수집기 커버리지 100%" | 수집기는 있고 `events` 적재만 없다. README·`flows/02`·`docs/01` 문구가 서로 달랐다 | 세 곳 문구 통일 |
| `universe` "명세만, 미구현" / 흐름 6 "코드 없음" | 둘 다 코드가 있다 (`universe` 는 테스트 24개, 흐름 6 은 `prototype/` 이 완성본) | README 수정 |

## F. 코드 정리 필요 (경로 처리)

경로 지정 방식이 세 가지로 섞여 있고, 구조 개편으로 일부가 깨졌다.

| 방식 | 어디 | 상태 |
|---|---|---|
| **절대경로 (하드코딩)** | `analysis/event-reaction/collect_sector_names.py:17` → `Path('C:/Users/KDA/Desktop/데이터분석')`<br>`analysis/event-reaction/config.json:4` → `"index_directory": "C:/Users/KDA/Desktop/데이터분석/data/raw/index_daily"` | **해결 (2026-12-07 확인).** `collect_sector_names.py` 는 `AIR_KIWOOM_ENV`, `config.json` 은 `${AIR_DATA_ROOT}` 를 쓴다 |
| **`__file__` 기준** | 대부분의 스크립트 (`HERE = Path(__file__).resolve().parent`) | 스크립트 자기 위치 기준으로 옆의 `data/`를 찾는다. 구조를 옮기면 깨진다. 반응 분석은 `AIR_REACTION_ROOT`, `05_kiwoom_history_duckdb.py` 는 `AIR_DATA_ROOT` 로 옮겼다 (→ F-2) |
| **config 파일 기준 상대경로** | `flows/05-anomaly-daily/config.json` → `"../data/raw"`<br>`analysis/event-reaction/config.json:3` → `"../air-ecos/data/release-times/..."` | **해결 (2026-12-07 확인).** 05 는 `${AIR_DATA_ROOT}`, event-reaction 은 `${AIR_EVIDENCE_ROOT}`·`${AIR_DATA_ROOT}` 를 쓴다 |

### 권고: 데이터 루트를 한 곳으로

환경변수 하나로 통일한다.

```python
DATA_ROOT = Path(os.environ.get("AIR_DATA_ROOT", "./data"))
```

그러면 받는 사람이 `AIR_DATA_ROOT`만 자기 환경에 맞추면 되고, 코드에서 절대경로가 사라진다. 지금처럼 파일마다 다른 기준을 쓰면 어디를 고쳐야 하는지 받는 사람이 알 수 없다.

**이 정리는 아직 하지 않았다.** 스크립트 여러 개를 동시에 고쳐야 하고, 원본(`데이터분석\pipeline`, `air-reaction` 등)과 사본이 갈라지는 문제가 있어 결정이 필요하다 (→ D절에 추가).

## 네트워크 (2026-12-06 실측)

수집 흐름을 돌리려면 외부 호출이 되어야 한다. 두 실행 환경의 허용 목록이 다르다.

| 호스트 | 클라우드 세션 | PC 연결 셸 | 쓰는 곳 |
|---|---|---|---|
| `kind.krx.co.kr` | 403 (프록시 거부) | **200 (된다)** | 공시 예정일 |
| `dart.fss.or.kr` (웹 목록) | 200 (많이 보내면 IP 단위로 막힘) | **200** | 공시 시각 |
| `ecos.bok.or.kr` | 403 | 403 | 흐름 3, ECOS 수집 |
| `opendart.fss.or.kr` | 403 | 403 | 공시 수집 |
| `api.kiwoom.com` | 403 | 403 | 시세 수집 |
| `globalmonitor.einfomax.co.kr` | 403 | 403 | 달력 중요도 |
| `pypi.org`, `github.com` | 200 | 200 | 패키지 설치 |

`403 Received HTTP code 403 from proxy after CONNECT` — 송신 프록시의 허용 목록이 막는 것이고,
셸에서 우회할 수 있는 종류가 아니다. 다른 명령으로 다시 시도하지 않는다.

**여는 방법**: Team·Enterprise 조직 소유자는 claude.ai 의 Admin settings → Capabilities 에서
네트워크 접근을 조정한다. 개인 플랜에는 해당 설정이 없을 수 있다.

**지금 할 수 있는 것**: KIND·DART 웹 목록은 PC 연결 셸에서 열린다. 공시 예정일(KIND)과
공시 시각(DART 웹)은 바로 돌릴 수 있다. DART 웹은 오래 돌리므로 사용자 PC 에서 직접 돌린다. 나머지는 키를 가진 PC에서 사람이 직접 돌린다 —
저장소 코드는 그대로 쓰면 된다.
