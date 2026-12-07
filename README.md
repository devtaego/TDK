# AIR 

공시·거시지표·뉴스에서 투자 관련 **사건**을 찾아내고, 고객 보유 비중과 사건 중요도를 조합해 **알림**을 보내는 서비스다. 여기에 더해 종목별 **주가 이상치**를 매일 판정해 알림을 보낸다.

이 저장소는 **코드와 설계 문서만** 담는다. 데이터는 들어 있지 않다 → [docs/02-data-placement.md](docs/02-data-placement.md)

---

## 1. 전체 흐름

```mermaid
flowchart TD
  subgraph IN[수집]
    N[실시간 뉴스]
    C[일정: ECOS + 공시]
    R[공식 자료 / 지정 언론사]
    M[시세: 일봉·분봉]
  end

  N --> CL[분류<br/>규칙 + 일부 LLM]
  CL --> EV[(사건 원장<br/>events / versions / evidence)]
  C --> SCH[(예정 일정)]
  SCH --> UI[사용자 일정 안내]
  SCH -. 예정 시각 도달 .-> R
  R --> EV

  EV --> NEW{신규 사건?}
  NEW -- 예 --> DEC[알림 결정<br/>중요도 × 보유비중]
  NEW -- 아니오 --> LINK[기존 사건에 근거만 연결]

  M --> BL[장마감 후<br/>이상치 기준선 산출]
  BL --> JUDGE[당일 수익률 판정]
  JUDGE --> DEC2[알림 결정<br/>보유·관심종목]

  IMP[(사건 중요도<br/>유형 × 섹터 반응)] --> DEC
  PF[(포트폴리오 / 관심종목)] --> DEC
  PF --> DEC2

  DEC --> OUT[알림 발송]
  DEC2 --> OUT
```

| # | 흐름                                               | 폴더                                                      | 상태                                           |
| - | -------------------------------------------------- | --------------------------------------------------------- | ---------------------------------------------- |
| 1 | 실시간 뉴스 → 분류 → 사건 적재 → 신규 사건 알림 | [`flows/01-news-realtime`](flows/01-news-realtime)       | 금리 결정만 분류 가능. 상시 스케줄러 없음      |
| 2 | 일정 수집 (하루 2회) → 사용자 일정 안내           | [`flows/02-calendar-sync`](flows/02-calendar-sync)       | ECOS·거시 일정만. **공시 일정 미구현**  |
| 3 | 예정 시각 도달 → 공식 자료 수집 → 알림           | [`flows/03-release-capture`](flows/03-release-capture)   | 과거 백필만. **예정 시각 트리거 미구현** |
| 4 | 알림 결정 (중요도 × 보유비중) → 발송             | [`flows/04-alert-dispatch`](flows/04-alert-dispatch)     | **미구현.** 명세만                       |
| 5 | 장마감 후 기준선 → 다음 거래일 판정 → 알림       | [`flows/05-anomaly-daily`](flows/05-anomaly-daily)       | 판정 로직 동작. 파라미터 조정 중. 발송 미연결  |
| 6 | 장중 이상치 (기준선 + 시간대별 분산)               | [`flows/06-anomaly-intraday`](flows/06-anomaly-intraday) | **미구현.** 전제 조건 미충족             |

흐름별 입력·출력·실행 시각·빠진 부분은 [docs/01-architecture.md](docs/01-architecture.md)에 있다.

---

## 2. 폴더 구조

```
flows/            흐름별 실행 단위 (위 표의 1~6)
shared/           여러 흐름이 쓰는 수집 모듈
  ecos/             ECOS 지표 값 수집 + 공식 발표 자료·발표시각 수집 (흐름 3의 코드가 여기 있다)
  disclosure/       DART·KIND 공시 수집과 연결 (흐름 2·3의 입력)
  market-data/      키움 시세 수집·적재 (흐름 5·6의 입력)
  universe/         종목 마스터·거래일 캘린더 (명세만, 미구현)
analysis/         오프라인 분석 → 결과를 서비스에 발행
  event-reaction/   사건 유형 × 섹터 반응 = 사건 중요도 (흐름 4의 입력)
db/
  migrations/       Supabase 스키마 변경 (적용 순서대로)
  queries/          운영 점검 쿼리
docs/             설계·결정·미완료 문서
prototypes/       실험 코드. 운영 경로 아님
```

---

## 3. 문서

| 문서                                                     | 내용                                                                    |
| -------------------------------------------------------- | ----------------------------------------------------------------------- |
| [01-architecture.md](docs/01-architecture.md)             | 흐름 6개의 입력·출력·실행 시각, **빠진 구성요소 보충**          |
| [02-data-placement.md](docs/02-data-placement.md)         | **Supabase vs 로컬 분담과 보존 정책**                             |
| [03-supabase-schema.md](docs/03-supabase-schema.md)       | 현재 스키마, 테이블별 건수, 뷰·함수, RLS                               |
| [04-event-model.md](docs/04-event-model.md)               | 사건 식별·버전·근거 연결·정정 규칙                                   |
| [05-alerting.md](docs/05-alerting.md)                     | 알림 결정 로직과 필요한 테이블                                          |
| [06-anomaly-rules.md](docs/06-anomaly-rules.md)           | 이상치 판정 규칙과 데이터 정제 규칙                                     |
| [07-open-items.md](docs/07-open-items.md)                 | **미완료·결정 대기 목록**                                        |
| [08-missing-components.md](docs/08-missing-components.md) | 빠진 구성요소가 각각 무엇인가 (거래일 캘린더, 중요도 발행, 스케줄러 등) |
| [docs/reference/](docs/reference)                         | 기존 인수인계 원문과 모듈별 상세 (갱신 안 함, 기록용)                   |

---

## 4. 시작하기

### 전제
- **Python 3.10 이상.** 저장소 전체가 3.10에서 파싱된다.
- 의존성은 폴더마다 `requirements.txt`가 있다. 필요한 폴더 것만 설치한다.
- **테스트 221개가 전부 통과한다** (아래 명령으로 확인).

### 환경변수

**경로는 전부 환경변수로 지정한다. 이 저장소에 절대경로는 없다.** 설정되지 않으면 조용히 엉뚱한 곳을 읽지 않고 **어느 변수를 설정해야 하는지 알려주며 멈춘다.**

| 변수 | 가리키는 곳 | 누가 쓰나 |
|---|---|---|
| `AIR_DATA_ROOT` | `analysis-data/parquet/prices` (아래에 `hist_daily/`, `index_daily/`, `daily_clean.parquet`) | 흐름 5, 반응 분석 |
| `AIR_EVIDENCE_ROOT` | `analysis-data/evidence` (아래에 `ecos/`, `disclosure/`) | 반응 분석 |
| `AIR_DUCKDB_ROOT` | `analysis-data/duckdb` (공시 DuckDB 3개) | 공시 수집·정정, ECOS 수집, 시세 수집 |
| `AIR_KIWOOM_ENV` | 키움 키가 든 `.env` 파일 경로 | `collect_sector_names.py` |
| `ECOS_API_KEY` | 한국은행 ECOS 인증키 | 흐름 3, ECOS 수집 |
| `AIR_OPENDART_API_KEY` | OpenDART 키 | 공시 수집 |
| `KIWOOM_APPKEY` / `KIWOOM_SECRETKEY` / `KIWOOM_BASE` | 키움 REST 키 | 시세 수집 |
| `AIR_DATABASE_URL` | 뉴스 직접 적재용 DB 연결 | 흐름 1 (선택) |
| `AIR_SCHEDULE_DATABASE_URL` | 일정 적재용 DB 연결 | 흐름 2 |
| `NAVER_CLIENT_ID` / `NAVER_CLIENT_SECRET` | 네이버 검색 (조회 전용) | 흐름 1 (선택) |

키는 저장소에 없다. 담당자에게 요청한다. 두 DB 변수는 **서로 바꿔 쓰지 않는다.**
`KIWOOM_*` 에는 수집 범위를 조절하는 변수가 더 있다 (`KIWOOM_START`, `KIWOOM_MARKETS` 등). `shared/market-data` 코드에서 확인한다.

### 로컬 데이터와 DuckDB

Supabase에 넣지 않는 계산용 데이터는 **구글 드라이브의 `analysis-data` 폴더**로 받는다 (약 1.5GB).
배치에서 판정하고 결과만 Supabase에 올리는 구조라서, 시세와 분석 중간 산출물은 전부 여기 있다.

| 폴더 | 내용 | 없으면 |
|---|---|---|
| `parquet/prices` | 일봉 4,326종목, 지수 47개, 5분봉, 클린 파일, 참조 CSV 3개 | 흐름 5·6, 반응 분석, 종목 이력이 안 돈다 |
| `parquet/ecos` | ECOS 수집 기록 (관측 3,594, 발표시각 180, 금통위 40, 일별 기준금리 1,826) | 과거 수집 결과를 대조할 수 없다 |
| `parquet/reaction` | 반응 분석 입력·결과 474개 | 별점 산출과 `prepare_storage.py` 가 안 돈다 |
| `evidence` | 검증 근거 JSON과 반응 분석 입력 | 반응 분석이 안 돈다 |
| `duckdb` | **공시 DuckDB 3개만** (아래) | 정정 매칭의 원천이 없다 |

#### DuckDB는 3개만 전달한다

| 파일 | 내용 | 크기 |
|---|---|---|
| `dart_all.duckdb` | OpenDART 공시 목록 913,067건 (`dart_list`, `dart_month`) | 92MB |
| `kind_timed_v2.duckdb` | KIND 분 단위 공시 79,172건 (`kind_timed`, `kind_month`) | 12MB |
| `link_v3.duckdb` | KIND↔DART 연결 (`kl4`, `kg5`, `dg5` 등 10개 테이블) | 10MB |

이 세 개만 공유 폴더에 있다. **DuckDB 1.6.0.dev214 에서 열리는 것을 확인했다.**
공시 쪽은 parquet 사본이 없어서 이 파일이 원천이다. 정정 매칭(`link_corrections.py`)은
여기서 공시 목록을 CSV로 뽑아 `--filings` 로 넣는다.

**나머지 4개는 전달하지 않는다. 받아도 쓸 수 없거나 필요가 없다.**

네 파일 모두 **읽고 적재하는 코드는 있다.** 빠져도 되는 이유는 코드가 없어서가 아니라, 적재하는 코드가 `create table if not exists` / `create or replace` 로 **처음부터 다시 만들기 때문**이다. 그래서 읽기 전용 단계(`prepare_macro_service.py`, `verify_*.py`, `06_check_min5.py`)를 **수집보다 먼저 돌리면 안내 메시지와 함께 멈춘다.** 수집을 먼저 돌린다.

| 파일 | 왜 빼는가 |
|---|---|
| `ecos.duckdb` | **열리지 않는다.** DuckDB 개발 빌드의 불안정 포맷(storage version 999)으로 기록돼 1.1.3·1.2.2·1.3.2·1.4.1·1.6.0.dev214 전부 거부한다. ECOS 코드는 `create table if not exists` 라서 **수집기가 DB를 스스로 만든다.** 과거 수집 기록은 `parquet/ecos` 에 온전히 있다 |
| `news.duckdb` | 같은 이유로 열리지 않는다. 내용은 참세상 9건 + GDELT 11건뿐이고, 수집기가 다시 만든다 |
| `reactions.duckdb` | 같은 이유로 열리지 않는다. `prepare_storage.py` 가 `parquet/reaction` 에서 다시 만든다 |
| `market.duckdb` | 3.1GB. **판정 파이프라인(흐름 5)이 읽지 않는다** — parquet만 읽는다. `05`·`09`(최초 대량 수집)가 적재하고 `06_check_min5.py`(5분봉 점검)가 읽으므로 **읽는 코드가 아예 없는 것은 아니다.** `daily_prices` 423만 / `index_daily` 9.2만 / `min5_bars` 3,316만 행은 `parquet/prices` 에 같은 내용이 있어 흐름 5·6과 반응 분석은 이 파일 없이 돈다. `06` 을 돌리거나 5분봉 원본 DB가 필요하면 따로 요청한다 |

DuckDB 파일 위치는 코드에 박아 두지 않았다. `AIR_DUCKDB_ROOT` 를 받은 폴더의 `analysis-data/duckdb`
로 설정한다. 설정하지 않으면 각 모듈의 `data/` 를 보고, 읽기 전용으로 여는 코드는 파일이 없을 때
조용히 넘어가지 않고 **어느 변수가 필요한지 알리며 멈춘다.** 쓰는 코드는 없으면 새로 만든다.

### 무엇이 지금 바로 돌아가나

| 대상 | 필요한 것 | 상태 |
|---|---|---|
| `flows/05-anomaly-daily` 이상치 판정 | `AIR_DATA_ROOT` | **바로 돈다** |
| `analysis/event-reaction` 반응 분석·별점 | `AIR_DATA_ROOT`, `AIR_EVIDENCE_ROOT` | **바로 돈다** (`collect_sector_names.py`만 키움 키) |
| `shared/universe` 거래일·종목 이력 | 테스트는 없이, 실행은 `ka10099` 스냅샷 CSV | **바로 돈다** |
| `shared/disclosure/link_corrections.py` | 테스트는 없이, 실행은 공시 목록 CSV | **바로 돈다** |
| `flows/02-calendar-sync` 조회 | 네트워크 | 돈다 (`--publish` 는 DB 연결 필요) |
| `flows/01-news-realtime` | 네트워크 + 출처 정책 | 돈다 (적재는 DB 연결 필요) |
| `flows/03-release-capture` | 코드는 `shared/ecos` 에 있다 | - |
| `shared/ecos` (지표 수집 + 발표 자료 수집) | 네트워크 + `ECOS_API_KEY` | 돈다 |
| `shared/market-data` | 네트워크 + 키움 키 | 돈다 |
| `flows/04-alert-dispatch`, `flows/06-anomaly-intraday` | - | **코드 없음.** 명세만 |

### 자격 증명

**`.env` 파일은 git에 올라가지 않는다** (`.gitignore`가 막는다). 받는 사람은 담당자에게 따로 받아 아래 위치에 둔다. `.env.example`이 형식을 보여 준다.

| 위치 | 들어가는 키 |
|---|---|
| `shared/ecos/.env` | `ECOS_API_KEY` |
| `shared/disclosure/.env` | `AIR_OPENDART_API_KEY` |
| `flows/01-news-realtime/.env` | `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` (선택) |
| `shared/market-data/.env` | `KIWOOM_APPKEY`, `KIWOOM_SECRETKEY` |

### 바로 해볼 것

```powershell
# 1) 데이터 받기 — docs/02-data-placement.md 의 드라이브 링크. 받은 뒤 체크섬 확인
$env:AIR_DATA_ROOT     = "D:\air\analysis-data\parquet\prices"
$env:AIR_EVIDENCE_ROOT = "D:\air\analysis-data\evidence"
$env:AIR_DUCKDB_ROOT   = "D:\air\analysis-data\duckdb"

# 2) 전체 테스트 221개 (네트워크·키 없이 돈다. 전부 OK 여야 한다)
foreach ($d in 'flows\01-news-realtime','flows\05-anomaly-daily','shared\ecos',
               'shared\disclosure','shared\universe','analysis\event-reaction') {
  Push-Location $d; python -m unittest discover -p 'test_*.py' -q; Pop-Location
}

# 3) 이상치 판정 — 데이터만 있으면 된다
cd flows\05-anomaly-daily
pip install -r requirements.txt
python daily_check.py --config config.json --date 2026-12-04
python run_validation.py --config config.json                          # 파라미터 재선택 (out/ 생성)
python daily_check.py --config config.json --verify-eval --sample 30   # 위 산출물과 대조
cd ..\..

# 4) 중요도 별점 — 데이터만 있으면 된다
cd analysis\event-reaction
pip install -r requirements.txt
python publish_importance.py `
  --profiles "$env:AIR_DATA_ROOT\..\reaction\data\market-adjusted-v4\profiles.parquet" `
  --out .\out --horizon 1 --cohort without_other_ecos_in_window `
  --model-run-id 3181e3bb-28b4-52e4-abe0-f3f727e08a34
cd ..\..

# 5) 거래일 캘린더 / 종목 이력 / 정정 매칭 — 데이터만 있으면 된다
cd shared\universe
python build_instrument_history.py --snapshot "$env:AIR_DATA_ROOT\stock_list_full_kiwoom.csv" `
  --asof 2026-12-06 --store .\store
cd ..\disclosure
# 공시 목록 CSV(rcept_no, stock_code, report_nm, rcept_dt)가 필요하다.
# analysis-data/duckdb/dart_all.duckdb 의 dart_list 에서 뽑는다.
python link_corrections.py --filings <공시목록.csv> --out .\out
cd ..\..
```

### 네트워크와 키가 있어야 도는 것

```powershell
# 공식 일정 (흐름 2) — 조회는 네트워크만, --publish 는 AIR_SCHEDULE_DATABASE_URL 필요
cd flows\02-calendar-sync
pip install -r requirements.txt
python collect_bok_schedule.py                 # 조회만
python collect_bok_schedule.py --publish       # DB 등록

# 뉴스 (흐름 1) — 출처 정책을 반드시 지정한다. 기본값은 한국은행 RSS다
cd ..\01-news-realtime
pip install -r requirements.txt
python air_news_collect.py --source-policy newscham-policy.json --start 2026-01-01 --end 2026-12-06 --limit 20
python air_news_collect.py --source-policy gdelt-policy.json --start 2026-11-25 --end 2026-11-27 --limit 20

# ECOS 지표 값 + 공식 발표 자료 (흐름 3) — shared/ecos 에 있다. 순차 실행한다
cd ..\..\shared\ecos
pip install -r requirements.txt
python collect_indicators.py --series KR_CPI_INDEX --start 2026-01-01 --end 2026-12-04
python priority_release_times.py                     # 중요 지표 발표 시각
python priority_release_times.py --yonhap-times      # 기준금리는 연합뉴스 1보 대용시각
python official_release_archive.py                   # 원 발표문 보관
python parse_release_vintages.py                     # 원문에서 수치 추출

# 공시 (DART / KIND)
cd ..\disclosure
pip install -r requirements.txt
python collect_dart_all.py --start 2026-01-01 --end 2026-12-06
python collect_kind_timed.py --start 2026-01-01 --end 2026-12-06
```

### 매일 운영 순서 (흐름 5)

**순서를 지켜야 한다.** 일봉 갱신이 실패했는데 판정이 돌면 어제 데이터로 오늘을 판정한다.

```powershell
cd shared\market-data
python 11_kiwoom_daily_update.py      # 일봉·지수 증분 갱신 (15:40 이후)
python 10_build_clean_daily.py        # 클린 플래그 재생성 -> daily_clean.parquet
cd ..\..\flows\05-anomaly-daily
python daily_check.py --config config.json --commit   # 판정 + 발송 장부 기록
```

세 스크립트 모두 `AIR_DATA_ROOT` 아래를 읽고 쓴다.
수정주가가 바뀐 종목(권리락·액면분할)은 `daily_update_restated.csv`에 쌓이고 **전체 재수집이 필요하다.**
클린 파일을 다시 만들지 않으면 판정이 옛 데이터로 돈다.

### Supabase

`db/migrations/` 는 **이미 운영 DB에 적용돼 있다. 다시 실행하지 않는다.** 새 환경을 만들 때만 번호 순으로 적용한다.
현재 상태는 `db/queries/` 로 조회하고, 스키마 설명은 [docs/03-supabase-schema.md](docs/03-supabase-schema.md)를 본다.
프로젝트 접근 권한은 담당자에게 요청한다.

## 5. 지금 돌아가는 것과 안 돌아가는 것

**동작 확인됨**

- ECOS 39계열 5년 수집, 기준금리 공식 PDF 40건 대조
- 거시 발표 시각 180건 (공식 140 + 연합뉴스 1보 대용 40)
- 공식 일정 수집 13건, Windows 예약 작업 등록 (07:00·17:00 KST)
- DART 공시 목록 913,067건, KIND 분 단위 79,172건, 둘의 연결 (묶음 일치 98.7%는 KIND 42,485건 시점 수치다)
- 업종 반응 분석: 지수 47개 × 발표 12유형, Supabase 적재 완료
- 이상치 판정: 파일럿 10종목 5년 검증, 무작위 대조 통과
- **사건 → 업종 → 종목 중요도 사슬 완성** (2026-12-06). 업종 45 · 종목 2,782 · 분류 2,680 ·
  프로필 3,240 · 종목영향 8,040. 질의는 `db/queries/instrument_impact.sql`
- **알림 테이블 5개 적용** (마이그레이션 13). 중복 발송 차단까지 확인
- **공시 예정일 수집기**: 실측 30건 커버리지 100% (`shared/disclosure/collect_disclosure_schedule.py`)
- **보존 정책 코드**: `ops/retention.py` (허용 목록 방식)

**안 되는 것**

- 뉴스 분류가 금리 결정 외 유형을 못 다룬다
- **일정 수집기가 발표 family 6개만 만든다** (RATE·PPI·CPI·GDP·GNI·BOP). 반응 분석은 12개를
  재는데 고용동향·산업활동·수출입·주택은 일정이 없어 사건으로 들어오지 않는다
- 포트폴리오·계좌 미연동. 알림 발송 코드가 없다 (테이블과 점수는 준비됨)
- 흐름 5가 발송 장부를 아직 로컬 CSV 로 쓴다 (`notification_deliveries` 로 옮겨야 한다)
- 히스테리시스 기준값과 상태 단위가 미정이다
- **실시간 시세 연결을 아직 하지 않았다.** 흐름 6(장중 이상치)의 전제이고, 지금 구조로는 장중에 아무것도 판정할 수 없다

**이번에 만든 것 (2026-12-06)**

- `shared/universe/trading_calendar.py` — 거래일 캘린더. 계산은 거래일만, 알림 발송은 모든 날
- `shared/universe/build_instrument_history.py` — 종목 마스터 갱신 이력 (폐지는 지우지 않고 닫는다)
- `shared/disclosure/link_corrections.py` — 정정 공시를 원공시에 잇는다 (`unique`만 자동, 나머지는 검토 큐)
- `analysis/event-reaction/publish_importance.py` — 중요도 **별 1~3개** (0~100 점수는 폐기)
- `flows/05-anomaly-daily` — 판정 근거를 함께 출력하도록 수정
- `db/migrations/12_watchlists.sql` — 관심 종목 (운영 DB 적용 완료)

전체 목록은 [07-open-items.md](docs/07-open-items.md)에 있다.
