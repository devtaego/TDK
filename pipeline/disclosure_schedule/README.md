# 공시 본문 속 예정일 (KIND) — 2026-12-08

회사가 공시 본문에 **적어 둔** 날짜를 그대로 옮긴다. 계산하거나 추측하지 않는다. 라벨을 못 찾으면 검토 큐로 보낸다.

| 공시 | 뽑는 값 (필드) | 대상 수 (2023-12 ~ 2026-12-07) |
|---|---|---|
| 유상증자결정 | 납입일 `payment_date` · 신주권교부예정일 `share_delivery_date` · 신주의 상장 예정일 `listing_date` | 5,282 |
| 기업설명회(IR) 개최 | 1. 일시 → 행사일 `event_date` (시작·종료일, 시작·종료 시각) · 게재일시 `posted_date` | 10,457 |
| 주주총회소집결의 | 일시 → 날짜 `meeting_date` (시각) · 구분 `meeting_kind` (정기/임시, 서식에 있을 때만) | 14,441 |

대상에서 뺀 것: 유상증자 **철회**, **자회사의 주요경영사항**(자회사 주식이라 이 종목 신주가 아님), IR **개최 결과**, 주총 **결과**.

코드: `collect_disclosure_dates.py` (data_analysis `shared/disclosure/collect_disclosure_schedule.py` 의 KIND 3단계 받기를 가져와 넓혔다).

## KIND 에서 확인한 것 (2026-12-08 실측)

- **정정 공시는 뷰어의 `selected` 문서를 받아야 한다.** 뷰어 `#mainDoc` 에는 정정 사슬 전체(원공시 → 정정1 → …)가 나오고
  첫 option 은 **원공시**다. 첫 option 을 쓰면 정정 공시도 원공시 본문을 받는다
  (예: 20261204000749 정정 공시 → 첫 option 은 2026-06-08 원공시, 납입일이 다르다).
  data_analysis 의 결산실적 예고 수집기(`collect_disclosure_schedule.py` `resolve_doc_no`)도 첫 option 을 쓰므로 **정정된 예고는 옛 날짜를 받는다** — 데이터팀에 알릴 것.
- 정정 본문 맨 앞에 '정정사항' 표(정정항목·정정전·정정후)가 있고, 같은 라벨(`9. 납입일`, `1. 일시`)이 본문에 한 번 더 나온다.
  **'정정전'/'정정후' 머리칸이 있는 표는 통째로 빼고** 본문 표에서 뽑는다. 본문에서 못 찾을 때만 정정사항 표의 정정후 값을 쓰고 `from_correction_table` 로 표시한다.
- 2026 본문은 UTF-8, meta charset 을 따른다 (euc-kr 로 먼저 풀면 깨진다).
- 서식 차이: IR 은 `1. 일시`(행사일 시작·종료 표) 와 `1. 일시 및 장소`(안내공시) 두 가지, 주총은 `2. 일시`(1. 구분 있음) 와 `1. 일시`(날짜·시간 칸) 두 가지. 시각은 `14:00`, `14 : 00`, `오전 10시 30분` 이 섞여 있다.
- KIND 상세검색 유형 코드: 주주총회관련 `0143`·증자/감자 `0145` → `disclosureType01`, 기업설명회(IR) `0423` → `disclosureType04`.
  12-01~04 목록 건수가 kind_timed 와 같다 (유상증자 29 = 29, 주총 40 = 40, IR 51 대 50).

### 표본 시험 (PC 리눅스 셸, 2026-12-08)

연도별·유형별로 고른 322건 (2023-12 24건, 2024·2025·2026 각 36건 + 최근·특정 달 묶음):
ok 320, **no_date 2** (주총: 법원 결정으로 소집 정지 '날짜 - / 시간 미정', 유상증자: 납입일 '-'), unresolved 0, error 0.
날짜 검사: 주총일은 공시 뒤 3~91일, 상장예정일은 공시 뒤 6~391일. 납입일이 공시보다 앞선 건은 모두 납입 뒤에 낸 정정 공시였다.
공시 1건 = 요청 3번, 간격 0.3초에서 **약 1.2~1.4초** → 3만 건 ≈ 10~12시간.

## 상태

| status | 뜻 | 내보내기 |
|---|---|---|
| `ok` | 첫째 필드와 필수 필드를 찾았다 (값이 '-' 여도 라벨이 있으면 찾은 것. 신주권교부예정일 '-' = 전자등록이라 흔하다) | parquet |
| `partial` | 첫째 필드는 찾았고 나머지 일부를 못 찾았다 | parquet + 검토 |
| `no_date` | 첫째 필드 라벨은 있는데 회사가 날짜를 적지 않았다 ('-', '미정') | 검토 |
| `unresolved` | 첫째 필드(납입일 / 행사일 / 주총 날짜)를 못 찾았다 | 검토 |
| `error` | 네트워크·구조 실패 | 다음 실행에서 다시 (`--max-attempts` 3) |

## 출력 (analysis-data)

| 파일 | 내용 |
|---|---|
| `duckdb/disclosure_dates.duckdb` | 진행 DB. `targets`(대상), `fetches`(상태·docNo·정정 사슬·**본문 표 칸 zlib 압축**), `dates`(필드별 값) |
| `parquet/disclosure/disclosure_dates.parquet` | 공시 × 필드 한 행. `acptno, filed_at, kind_code, stock_code, rcept_no, name, title, doc_type, is_correction, market, doc_no, chain_first_doc_no, chain_len, is_current, field, date, end_date, time, end_time, value_text, from_correction_table, status, rule_version` |
| `evidence/disclosure/disclosure_dates_check.json` | 유형별 건수·상태, 필드별 날짜 채움, 사슬 수, 최신 버전 못 받은 사슬 |
| `evidence/disclosure/disclosure_dates_review.csv` | 검토 큐 (no_date · partial · unresolved · error) |
| `evidence/disclosure/dates_samples/*.htm` | 라벨 규칙을 정할 때 본 표본 본문 11개 (테스트 `fixtures/` 와 같다) |

- **정정 버전 묶기**: `chain_first_doc_no` 가 같으면 한 건의 버전들이다. 쓸 때는 `is_current = true` 만 쓴다
  (사슬에서 뷰어가 최신이라고 한 docNo). 같은 회사가 같은 유형을 여러 건 내도 사슬이 다르면 섞이지 않는다.
- `stock_code` 는 `evidence/disclosure/kind_full_map.json`(KIND 회사코드→종목코드), `rcept_no`(DART 접수번호)는 `parquet/disclosure/kind_time_seed.parquet` 로 붙인다. 없으면 빈칸.
- 본문 표 칸을 저장하므로 라벨 규칙을 바꾸면 `--reextract` 로 다시 받지 않고 다시 뽑는다 (`RULE_VERSION` 을 올린다).

## 실행 (PC PowerShell)

```powershell
cd "$HOME\Documents\TDK-briefing-holiday"
git pull
python -m pip install -r pipeline\disclosure_schedule\requirements.txt
$ad = "C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)\analysis-data"
$py = "pipeline\disclosure_schedule\collect_disclosure_dates.py"

# 1) 대상 3만 건 등록 (kind_timed_v2) + 12-05 이후 새 공시를 KIND 목록에서 추가. 받지는 않는다
python $py --out-root $ad --seed-duckdb "$ad\duckdb\kind_timed_v2.duckdb" --no-fetch
python $py --out-root $ad --list-start 2026-12-05 --no-fetch

# 2) 받기. 최신 공시부터 받고, 언제 끊어도(Ctrl+C) 다시 실행하면 남은 것만 받는다
python $py --out-root $ad
#    나눠서 받으려면:  --since 2026-01-01   /   --types RIGHTS_ISSUE   /   --limit 3000
```

- 다 받는 데 10~12시간. 브리핑에 바로 쓰는 것은 **아직 오지 않은 날짜**라서 최근 공시부터 받는 순서가 맞다. 몇 시간 돌리고 끊어도 최근 몇 달은 채워진다.
- 매일 새 공시를 받는 운영 실행기는 PC 가 아닌 서버에서 돌려야 한다 (아래 '해야 할 일').

## 해야 할 일 (하지 않은 것)

- **매일 갱신**: `--list-start <어제> --list-end <오늘>` 한 번이면 새 공시와 새 정정 공시를 받는다 (정정은 새 접수번호로 목록에 나온다). 서버 일정에 넣어야 한다. 사용자 PC 는 실행기로 쓰지 않는다.
- **서버 일정에 넣기**: 위 매일 갱신을 상시 런너에 등록 (경제지표 일정·환율국고채와 같이).
- **운영 Supabase 적재는 하지 않았다.** 새 표는 필요 없다. 경제지표 일정이 이미 들어가는 **`air.events` + `air.event_versions`(stage='scheduled')** 에
  공시 일정도 넣으면 된다 (2026-12-08 운영 조회). 지금 그 자리에는 시장 전체(`scope_kind='market'`) 경제지표 일정 13건만 있고,
  종목 공시는 `scope_kind='issuer'` + `air.event_targets`(instrument_id) 로 이미 쓰는 모양이다 (지난 공시 'announced' 78건). 필요한 것:
  - 동기화 함수 (예: `air.sync_disclosure_schedule(jsonb)`, `sync_bok_schedule` 과 같은 방식: 키로 찾고 바뀌면 revision 을 올린다).
    키 예: `KR:KIND:<chain_first_doc_no>:LISTING` — 공시 한 건에 날짜가 여럿이라(납입일·상장일) 필드마다 사건 하나. 정정은 같은 키의 새 revision
  - 유형: 유상증자 → `CAPITAL.EQUITY_ISSUE`, 주총 → `GOVERNANCE.MEETING_VOTE` 는 있다. **IR 유형은 `event_types` 에 없다** → 추가 필요
  - `event_targets` 에 종목 연결 (`kind_code` → `stock_code` → `air.instruments`)
  - 앱 `UPCOMING_SQL` 은 `case_key like 'KR:%'` 인 scheduled 를 전부 읽고 종목은 업종 영향 표로만 붙인다 → 종목 공시 일정은 `event_targets` 로 내 종목만 거르게 바꿔야 한다
- **앱 서버는 건드리지 않았다.** 브리핑 '다가오는 일정'에 내 종목의 납입일·신주 상장일·주총·IR 을 붙이려면 `app/clients/air_db.py` 에서 위 표를 읽는 코드가 필요하다.
- data_analysis 결산실적 예고 수집기의 첫 option 문제(위)를 데이터팀에 전달.

## 테스트

```
pytest -q pipeline/disclosure_schedule
```
표본 본문 11개(정정 3건 포함)로 라벨·정정표 제외·시각 형식·no_date·뷰어 selected·목록 [정정] 표시·저장/이어받기/버전 묶기/내보내기를 확인한다. 네트워크를 쓰지 않는다.
