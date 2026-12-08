# 일정 수집 (흐름 2) — TDK 복사본, 지표 확장 (2026-12-08)

> data_analysis `flows/02-calendar-sync` (57ac8e5) 를 복사해 **고용동향·산업활동동향·연간 국민계정** 일정을 더했다.
> 아래 원래 README 는 그대로 두었다. 바뀐 것은 이 절만 보면 된다.

## 무엇을 더했나

| 지표 (family) | 원천 | 일정 키 | type_code |
|---|---|---|---|
| 고용동향 (LABOR) | 국가데이터처 월간 보도계획 `YYYY년 M월 고용동향` | `KR:MODS:LABOR:<대상월>:release` | `MACRO_RELEASE.LABOR` |
| 산업활동동향 (INDUSTRY) | 같은 보도계획 `YYYY년 M월 산업활동동향` | `KR:MODS:INDUSTRY:<대상월>:release` | `MACRO_RELEASE.PRODUCTION_TRADE` |
| 연간 국민계정 (NATIONAL_ACCOUNTS) | 한국은행 공표일정 `YYYY년 국민계정(확정) 및 YYYY년 국민계정(잠정)` | `KR:BOK:NATIONAL_ACCOUNTS:<최근 연도>:<단계>` | `MACRO_RELEASE.GROWTH` |

- 보도자료명이 꼴과 **전부** 맞을 때만 받는다 ("일자리행정통계", "기준순환일 설정" 같은 부가 자료는 안 받는다). "M월 및 연간" 도 받는다
- 연간 국민계정은 1년에 한 번(6월). 한국은행이 다음 해 공표일정을 올려야 잡힌다 (2026-12-08 기준 2027년 표는 아직 없음)

## 못 한 것 · 뺀 것

| family | 이유 |
|---|---|
| TRADE (수출입 최초, 산업통상부) | **빼기로 했다 (사용자 결정 2026-12-08).** 공식 발표 일정표가 없다. 보도자료는 매월 초에 나오지만 '매월 1일' 같은 날짜를 만들어 넣지 않는다 (흐름 2 원칙: 날짜를 계산하지 않는다) |
| TRADE_FINAL (수출입 확정, 관세청) | 같은 이유로 뺐다 |
| HOUSING (주택가격, 한국부동산원) | 반응 표본 0 이라 일정이 있어도 점수를 못 준다. 보류 (공백_해결방법 5번) |

## 확인한 것 (2026-12-08)

- **실제 사이트로 수집 (운영 적재 없이):** 국가데이터처·한국은행 원천에서 다가오는 일정 15건. 새로 잡힌 것은
  `2026년 11월 고용동향` 12-16 08:00 (`KR:MODS:LABOR:2026-11:release`), `2026년 11월 산업활동동향` 12-30 08:00 (`KR:MODS:INDUSTRY:2026-11:release`).
  1·2월 보도계획은 아직 안 올라와 있다. 연간 국민계정은 2027년 공표일정이 올라오면 잡힌다
- **운영 `air.sync_bok_schedule` 는 마이그레이션 04 와 글자까지 같다** (md5 b14d9e31…, 12-08 조회)
- **로컬 Postgres 16 에서 04 와 25 를 돌려 봄:** 04 는 새 키가 든 배치를 통째로 거절, 25 는 7건 생성 → 다시 돌리면 7건 unchanged.
  잘못된 것은 25 도 거절: LABOR 키에 PRODUCTION_TRADE 유형, 모르는 지표(`KR:MODS:TRADE`), 국가데이터처 키에 한국은행 주소, 국민계정 키에 월(`2026-06`)

## 같이 고친 세 곳 (하나만 고치면 멈춘다)

| 파일 | 내용 |
|---|---|
| `schedule_family.py` | `INDICATOR_TO_FAMILY` 에 LABOR·INDUSTRY·NATIONAL_ACCOUNTS |
| `25_schedule_labor_industry_na.sql` | `air.sync_bok_schedule` 가 새 키·유형을 받게 (마이그레이션 04 그대로 + 허용 범위만). 운영 함수가 04 와 같은 것을 12-08 확인 (md5) |
| `instrument_impact.sql` | 지표 → family `ind` CTE 에 세 줄 |

**운영 적재 순서:** 마이그레이션 25 적용 → `collect_bok_schedule.py --publish`.
**마이그레이션 25 는 2026-12-08 운영에 적용했다** (`25_schedule_labor_industry_na`, 사용자 지시). 적용 전 운영 함수 md5 = 04, 적용 뒤 LABOR 한 건을 넣고 되돌리는 시험에서 created 1.
남은 것: 이 코드로 `--publish` 를 **서버 일정**에 넣기 (지금 PC `AIR-BOK-Schedule` 은 data_analysis 코드라 새 지표를 만들지 않는다). 25 없이 `--publish` 하면 새 키에서 `Invalid BOK schedule record` 로 전체가 거절된다 (한 배치가 한 트랜잭션).
운영 적재·정기 실행은 다른 배치와 같이 상시 런너에서 (공백_해결방법 3번). data_analysis 쪽 `AIR-BOK-Schedule` 이 이 코드를 쓰려면 그쪽 폴더에도 같은 변경이 필요하다.

---

# 흐름 2 — 일정 수집 (하루 2회)

## 실행
```powershell
python collect_bok_schedule.py              # 조회만
python collect_bok_schedule.py --publish     # DB 등록
```
예약 작업 설치: `register_schedule.ps1` → Windows 작업 `AIR-BOK-Schedule`, **07:00·17:00 KST**.
DB 변수는 `AIR_SCHEDULE_DATABASE_URL`이다. 뉴스의 `AIR_DATABASE_URL`과 바꿔 쓰지 않는다.
연결 정보는 등록한 Windows 계정의 DPAPI로 보관한다. 공유 자료에 포함하지 않는다.

## 수집 대상과 규칙
| 일정 | 원천 | 키 |
|---|---|---|
| 금통위 기준금리 결정 | 한국은행 연도별 결정회의 목록 (`pYear`) | 회차 기준 |
| PPI·GDP·국민소득 | 한국은행 월간 공표일정 (`date=YYYY-MM`) | 기준월/분기 + 속보·잠정·확정 |
| 국제수지 | 같은 월간 표 | `MACRO_RELEASE.BALANCE_OF_PAYMENTS` |
| 통화 및 유동성 | 같은 월간 표 | `MACRO_RELEASE.MONEY_SUPPLY`. 한 발표 안의 구성 통계는 일정 1건 |
| 국내 CPI | 국가데이터처 월간 보도계획 (`oa_mm`) | `KR:MODS:CPI:<대상월>:release`. 공표일이 바뀌어도 대상월 키는 유지 |

- 현재 달과 이후 2개월을 확인하고 지난 일정은 제외한다. CPI는 보도계획의 대상 연월이 일치하는 달만 처리한다
- CPI 유형은 PPI와 같은 `MACRO_RELEASE.INFLATION`이다. **대상월**로 회차를 구분한다
- 등록은 `air.sync_bok_schedule(jsonb)`가 한다. 같은 키·내용은 `unchanged`, 날짜·시각·제목 변경은 새 버전, **이미 발표된 사건은 예정으로 되돌리지 않는다**
- 시각을 확인할 수 없으면 날짜만 저장한다

## 상태
- 사용자 PC 조회 결과 13건 (금통위 8, CPI 1, PPI 1, 국민소득 1, 국제수지 1, 통화·유동성 1)
- CPI 최초 적재 `created=1`, 동일 재호출 `unchanged=1` 확인
- **갱신된 수집기가 예약 시각에 실제로 돌아 DB에 반영됐는지 로그 확인이 남아 있다**

## 미구현

- **공시 일정의 `events` 적재.** 회사가 공표한 예정일을 받아오는 것이 범위다.
  - KIND `결산실적공시예고` 공시가 원천이다. 예정일을 뽑는 수집기는 있다 (아래 "공시 예정일" 절). **일정(`event_versions`)으로 적재하는 부분이 없다**
  - 공시일을 **계산하거나 예측하지 않는다.** 법정기한 역산, 과거 패턴 추정은 이 프로젝트 범위가 아니다
- (참고) 거래일 캘린더는 `shared/universe` 에 있다. 다만 일정 안내 D-1 은 달력 하루 전이라 거래일 계산이 필요 없다
- 일정 변경 시 사용자 알림 여부

## 공시 예정일 (2026-12-06)

회사가 공표한 결산실적 공시예정일 수집기가 생겼다 →
[`../../shared/disclosure/collect_disclosure_schedule.py`](../../shared/disclosure/collect_disclosure_schedule.py)

실측 30건 커버리지 100%. 다만 `events` 적재는 아직이다. 넣을 때 `source_documents` 와
`event_evidence` 를 함께 만든다. **여전히 날짜를 계산하지 않는다** — 회사가 준 날짜를 옮긴다.

## 일정 키가 발표 family 를 담는다 (2026-12-06)

`schedule_key` 와 `events.case_key` 의 **3번째 세그먼트가 지표**이고 그것이 발표 family 다.

```
KR : BOK : PPI : 2026-11 : preliminary
└┬┘  └┬┘  └┬┘
 │    │    └ 지표 = family
 │    └ 기관
 └ 국가
```

이것이 없으면 종목 중요도를 고를 수 없다. `type_code` 만으로는 안 정해지기 때문이다 —
`MACRO_RELEASE.INFLATION` 은 CPI 와 PPI 둘이다. 실제로 두 사건의 종목 중요도 평균이
**CPI 2.53 / PPI 1.19** 로 갈린다. 합치면 둘 다 틀린다.

| 파일 | 역할 |
|---|---|
| `schedule_family.py` | 지표 → family 정본. **모르는 지표면 멈춘다** |
| `collect_bok_schedule.py` | 수집한 키 전부가 해석되는지 검사. 안 되면 수집을 중단한다 |
| `../../db/queries/instrument_impact.sql` | `case_key` 에서 family 를 끌어온다 (인자 아님) |

**새 지표를 수집기에 넣으면 `schedule_family.py` 도 같이 고친다.** 안 고치면 수집이 멈추고,
조용히 family 없는 사건이 쌓이지 않는다.

지금 수집하는 지표는 6개(RATE·PPI·CPI·GDP·GNI·BOP)뿐이다. M2 는 수집하지만 반응 분석
family 가 없다. 나머지 7개 family 는 일정 자체가 없다 → `docs/07-open-items.md` A12.
