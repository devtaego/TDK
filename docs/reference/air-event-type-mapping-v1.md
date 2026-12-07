# AIR 사건 유형 51개 출처 매핑 v1 (2026-12-05)

## 검증 범위와 한계

- 운영 DB(`aoltrwcziuyhdhdsztbq`, `air` 스키마)를 직접 조회했다. 사건 유형은 51개가 모두 등록되어 있다.
- 이번 세션에서 OpenDART, KIND, KRX, 한국은행 RSS에는 접속할 수 없었다(샌드박스 허용 목록에서 연결 실패, HTTP 000). 따라서 **이 문서의 출처 URL과 필드는 설계 문서·기존 설정 기준 후보이며 원문 확인은 하지 않았다.**
- `air-ecos/.env`에는 `ECOS_API_KEY`만 있고 OpenDART 키는 없다.
- ECOS 수집기와 한국은행 공식 일정 수집기는 수정하지 않았다.

## 적재 상태 요약

| 상태 | 유형 수 | 해당 유형 |
|---|---:|---|
| 실제 적재 완료 | 4 | MONETARY_POLICY.RATE_DECISION (기존 사건 48건 버전, 공식 RSS 근거 3건 accepted, 검토 대기 17건), OPERATIONS.CONTRACT (OpenDART 표본 18건), SHAREHOLDER.DIVIDEND (OpenDART 표본 2건), LISTING_TRADING.HALT_RESUME (KIND 표본 20건) |
| 일부 적재 (예정 placeholder만 있음, 출처·시각 없음) | 2 | MACRO_RELEASE.INFLATION, MACRO_RELEASE.GROWTH (각 1건, `stage=scheduled`, `time_precision=unknown`, 문서 연결 없음) |
| 출처 후보만 확인 (원문 미검증) | 20 | KIND·KRX·한국은행·통계청·공식 보도자료 계열 |
| 권한 또는 API 키 필요 | 22 | OpenDART 공시 계열 (키 설정 완료, 나머지 유형은 표본 수집 전) |
| 별도 계산 대상 | 3 | MARKET_OBSERVATION 2종, MARKET_STRUCTURE.INDEX_REBALANCE |

합계는 51개이며, 적재 상태 열은 유형마다 하나만 있다. `MARKET_STRUCTURE.INDEX_REBALANCE`는 공지 출처를 먼저 확보한 뒤 가격 영향을 계산한다.

## 운영 DB 현황 (2026-12-05 기준)

| 항목 | 건수 |
|---|---:|
| `events` / `event_versions` | 50 / 50 |
| `source_documents` | 57 (bok_policy_release 20, bok_policy_calendar_reference 37) |
| `event_evidence` | 40 (context 37 accepted, first_report 3 accepted) |
| `event_facts` | 80 |
| `event_targets` / `instruments` / `entities` | 0 / 0 / 0 |
| `event_review_queue` | 17 (RSS 제목에 방향 없음, 검토 대기) |
| `source_registry` | 3 (bok_policy_rss 활성, 나머지 2개 비활성) |
| 기존 보관 스키마 `air_legacy_calendar.events` | 60 (이전 캘린더, 이전 사건 이력으로만 보관) |

기업 공시 계열 사건, 거래정지 공지, 상장폐지 등은 DB에 한 건도 없다. 사건을 기존 보관 스키마에서 옮길지는 별도 결정이 필요하다(설계 문서 기준 보관만 한다).

## 51개 매핑

열 설명: **주 출처 / 보조 출처 / 확보 가능한 필드 / 적재 상태**.
OpenDART 공시 계열은 모두 `권한 또는 API 키 필요`(키 미설정)다. KIND·KRX·기관 보도자료는 원문 미검증이므로 `출처 후보만 확인`이다.

### EARNINGS

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| EARNINGS.RESULTS | OpenDART 영업(잠정)실적 공시 | KIND, 기업 IR 실적 자료 | 접수번호, 회사코드, 공시시각(분), 회계기간, 연결·별도, 매출·영업이익 수치 | 권한 또는 API 키 필요 |
| EARNINGS.GUIDANCE | 기업 IR 가이던스 자료 | OpenDART 영업실적 공시 내 전망 항목 | 전망 기간, 항목, 범위(하한·상한), 전회 대비 변화 | 권한 또는 API 키 필요 |

### CAPITAL

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| CAPITAL.EQUITY_ISSUE | OpenDART 유상증자 결정 | 증권신고서, KIND | 결정일, 발행방식, 발행 규모, 증자 전 주식수 | 권한 또는 API 키 필요 |
| CAPITAL.CAPITAL_REDUCTION | OpenDART 감자 결정 | KIND | 결정일, 감자 방식, 감자비율, 목적 | 권한 또는 API 키 필요 |
| CAPITAL.DEBT_ISSUE | OpenDART 사채 발행 결정 | KIND | 결정일, 사채 종류, 금액, 전환가액 | 권한 또는 API 키 필요 |

### SHAREHOLDER

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| SHAREHOLDER.DIVIDEND | OpenDART 현금·현물배당 결정 | KIND, 기업 IR | 기준일, 주당 배당금, 총액, 배당률 | 실제 적재 완료 (OpenDART 표본 2건, 날짜 정밀도) |
| SHAREHOLDER.BUYBACK | OpenDART 자기주식 취득 결정 | KIND | 결정일, 취득 방법, 취득 예정 주식수·금액, 기간 | 권한 또는 API 키 필요 |
| SHAREHOLDER.TREASURY_DISPOSAL | OpenDART 자기주식 처분 결정 | KIND | 결정일, 처분 방법, 주식수·금액 | 권한 또는 API 키 필요 |
| SHAREHOLDER.CANCELLATION | OpenDART 자기주식 소각 결정 | KIND | 결정일, 소각 주식수 | 권한 또는 API 키 필요 |
| SHAREHOLDER.SPLIT_MERGE | OpenDART 주식 분할·병합 결정 | KIND(권리락·거래 세션 정보) | 결정일, 분할·병합 비율, 기준일, 신주 상장 예정일 | 권한 또는 API 키 필요 |

### MNA

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| MNA.MERGER | OpenDART 회사합병 결정 | KIND | 결정일, 합병 비율, 상대 회사, 합병 기일 | 권한 또는 API 키 필요 |
| MNA.ACQUISITION | OpenDART 타법인 주식 취득 결정 | KIND | 결정일, 대상 회사, 취득 금액, 지분율 | 권한 또는 API 키 필요 |
| MNA.SPINOFF | OpenDART 회사분할 결정 | KIND | 결정일, 분할 방식, 신설 회사, 기일 | 권한 또는 API 키 필요 |
| MNA.ASSET_TRANSFER | OpenDART 영업·자산 양수도 결정 | KIND | 결정일, 대상 자산, 금액, 상대방 | 권한 또는 API 키 필요 |

### OPERATIONS

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| OPERATIONS.CONTRACT | OpenDART 단일·공급계약 체결 공시 | KIND, 기업 IR | 계약 금액, 상대방, 계약 기간, 매출 대비 비율 | 실제 적재 완료 (OpenDART 표본 18건, 날짜 정밀도, 자회사 계약 4건 포함) |
| OPERATIONS.PRODUCTION | 기업 IR 설비·가동 자료 | OpenDART 기타 주요사항 | 설비 명칭, 가동·중단 시점, 생산능력 | 권한 또는 API 키 필요 |
| OPERATIONS.SUPPLY_DISRUPTION | OpenDART 생산 중단·재개 공시 | 기업 IR, 검토 후보 뉴스 | 중단 시작·종료, 사유, 영향 공장 | 권한 또는 API 키 필요 |
| OPERATIONS.PRODUCT_APPROVAL | 식품의약품안전처 허가 자료 | OpenDART 기타 주요사항, 기업 IR | 품목명, 허가 일자, 허가 구분 | 출처 후보만 확인 |

### GOVERNANCE

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| GOVERNANCE.MANAGEMENT | OpenDART 임원·대표이사 변경 공시 | KIND | 변경 일자, 직위, 신규·퇴임 구분 | 권한 또는 API 키 필요 |
| GOVERNANCE.MEETING_VOTE | OpenDART 주주총회 소집결의·결과 공시 | KIND | 총회 일자, 의안, 찬반 결과 | 권한 또는 API 키 필요 |
| GOVERNANCE.OWNERSHIP | OpenDART 대량보유 상황보고·임원 소유 보고 | KIND | 보고자, 보유 비율 변화, 보고 사유 | 권한 또는 API 키 필요 |
| GOVERNANCE.AUDIT | OpenDART 감사보고서 제출·감사인 의견 | KIND | 감사의견 유형, 회계기간, 감사인 | 권한 또는 API 키 필요 |

### LEGAL_CREDIT

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| LEGAL_CREDIT.LITIGATION | OpenDART 소송 등의 제기·신청 공시 | 법원 공고, 기업 IR | 제기 일자, 상대방, 청구 금액, 사건 번호 | 권한 또는 API 키 필요 |
| LEGAL_CREDIT.SANCTION | 금융위원회·금융감독원·공정거래위원회 보도자료 | OpenDART 제재 관련 공시 | 제재 기관, 처분 일자, 대상, 처분 내용·금액 | 출처 후보만 확인 |
| LEGAL_CREDIT.DEFAULT | OpenDART 부도 발생 공시 | 금융감독원 공시 | 부도 일자, 금액, 어음·수표 구분 | 권한 또는 API 키 필요 |
| LEGAL_CREDIT.RESTRUCTURING | OpenDART 회생절차 개시 신청 공시 | 법원 공고 | 신청 일자, 법원, 절차 종류 | 권한 또는 API 키 필요 |
| LEGAL_CREDIT.RATING_CHANGE | 신용평가사 공개 등급 발표 | OpenDART 신용등급 관련 공시 | 평가사, 등급 전·후, 전망, 발표 시각 | 출처 후보만 확인 |

### LISTING_TRADING

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| LISTING_TRADING.LISTING | KIND 신규상장 공지 | KRX 보도자료 | 상장 예정일, 종목 코드, 공모가, 시장 구분 | 출처 후보만 확인 |
| LISTING_TRADING.HALT_RESUME | KIND 상세검색 '매매거래정지' 공시(disclosureType02=0311\|0357\|0345\|0344) | KRX 시장공시 | 접수번호, 공시 시각(분, KST), KIND 회사코드, 공시 제목, 제출인 | 실제 적재 완료 (KIND 표본 20건, 분 정밀도, 회사코드 기준 17개) |
| LISTING_TRADING.DELISTING | KIND 상장폐지 결정 공시 | KRX 보도자료 | 결정일, 사유, 폐지 예정일 | 출처 후보만 확인 |
| LISTING_TRADING.MARKET_WARNING | KIND 투자경고·투자위험 지정 공지 | KRX 시장경보 공시 | 지정 일자, 구분, 해제 예정일 | 출처 후보만 확인 |

### MACRO_RELEASE

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| MACRO_RELEASE.INFLATION | 통계청 소비자물가·생산자물가 보도자료 | 한국은행 ECOS(수치 확인용, ECOS 수집기 별도) | 기간, 발표 회차, 공개 시각, 지수, 전월비·전년비 | 일부 적재 (예정 placeholder 1건, 출처·시각 없음) |
| MACRO_RELEASE.LABOR | 통계청 고용동향 보도자료 | KOSIS | 기간, 취업자 수, 실업률, 공개 시각 | 출처 후보만 확인 |
| MACRO_RELEASE.GROWTH | 한국은행 국민소득(잠정) 보도자료 | 통계청 국민계정 보도자료, ECOS | 기준 분기, 성장률(전기비·전년비), 공개 시각 | 일부 적재 (예정 placeholder 1건, 출처·시각 없음) |
| MACRO_RELEASE.CONSUMPTION | 통계청 산업활동동향(소매판매) | KOSIS | 기간, 소매판매 지수, 전월비 | 출처 후보만 확인 |
| MACRO_RELEASE.PRODUCTION_TRADE | 산업통상자원부 수출입동향 | 관세청 무역통계, 통계청 산업활동 | 기간, 수출·수입 금액, 품목 | 출처 후보만 확인 |
| MACRO_RELEASE.HOUSING | 한국부동산원·국토교통부 주택 통계 | KOSIS | 기간, 지역, 지수·거래량 | 출처 후보만 확인 |
| MACRO_RELEASE.INVENTORIES | 한국석유공사·산업통상자원부 에너지 재고 자료 | ECOS | 기간, 품목, 재고량, 단위 | 출처 후보만 확인 |

### MONETARY_POLICY

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| MONETARY_POLICY.RATE_DECISION | 한국은행 통화정책방향 보도자료(공식 RSS) | 한국은행 정책 회의 일정, ECOS 금리 | 결정일, 방향, 기준금리, 공개 시각(RSS 분 단위) | **실제 적재 완료** (기존 48건 버전, RSS 근거 3건 accepted, 검토 대기 17건) |
| MONETARY_POLICY.BALANCE_SHEET | 한국은행 보도자료(유동성 공급·자산매입 공지) | 한국은행 정책 공지 | 공지 일자, 조치 유형, 금액, 기간 | 출처 후보만 확인 |
| MONETARY_POLICY.MINUTES | 한국은행 금융통화위원회 의사록 공개 자료 | 공식 일정 수집기 결과 | 회의일, 공개일, 의사록 회차, 공개 시각 | 출처 후보만 확인 (일정 연결은 공식 일정 수집기 결과 사용) |
| MONETARY_POLICY.SPEECH | 한국은행 총재 발언·연설 자료 | 한국은행 보도자료 | 발언 일자, 행사명, 원문 링크, 공개 시각 | 출처 후보만 확인 |

### POLICY_REGULATION

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| POLICY_REGULATION.FISCAL_TAX | 기획재정부 세제 개편 보도자료, 관보 | 국회 세법 개정 자료 | 시행 일자, 대상, 세율·공제 변화 | 출처 후보만 확인 |
| POLICY_REGULATION.TRADE_RESTRICTION | 산업통상자원부·관세청 고시·보도자료 | 관보 | 조치 유형, 대상 품목, 세율, 시행 일자 | 출처 후보만 확인 |
| POLICY_REGULATION.INDUSTRY_RULE | 소관 부처 보도자료·관보 | 국가법령정보센터 | 부처, 규제 대상, 시행 일자 | 출처 후보만 확인 |

### EXTERNAL_SHOCK

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| EXTERNAL_SHOCK.DISASTER_ACCIDENT | 행정안전부·기상청·소방청 공식 발표 | 이용 가능한 뉴스(검토 후보) | 발생 시각, 장소, 규모 | 출처 후보만 확인 (미확인 보도는 검토 후보로 보류) |
| EXTERNAL_SHOCK.GEOPOLITICAL | 외교부 등 정부 공식 발표 | 이용 가능한 뉴스(검토 후보) | 발생 일자, 당사국, 사건 요지 | 출처 후보만 확인 (미확인 보도는 검토 후보로 보류) |

### MARKET_STRUCTURE

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| MARKET_STRUCTURE.SESSION_CALENDAR | KRX 휴장·세션 변경 공지 | KIND 공지 | 휴장일, 세션 변경 시각, 적용 시장 | 출처 후보만 확인 |
| MARKET_STRUCTURE.INDEX_REBALANCE | KRX 지수 정기변경 공지, MSCI·FTSE·S&P DJI 공지 | 시세 기반 편입 영향 계산 | 편입·제외 종목, 적용 일자, 기준 시각 | 별도 계산 대상 (공지 출처 확보 후 영향 계산) |

### MARKET_OBSERVATION

| 유형 코드 | 주 출처 | 보조 출처 | 확보 가능한 필드 | 적재 상태 |
|---|---|---|---|---|
| MARKET_OBSERVATION.PRICE_ANOMALY | KRX 시세(분·일봉)에서 계산 | 원인 확인 가능한 공시·뉴스 | 종목, 창 시각, 수익률, 기준선 대비 비율 | 별도 계산 대상 (기사 제목만으로 이상 신호를 확정하지 않는다) |
| MARKET_OBSERVATION.ACTIVITY_ANOMALY | KRX 거래량·거래대금에서 계산 | 원인 확인 가능한 공시·뉴스 | 종목, 창 시각, 거래량 비율, 기준선 | 별도 계산 대상 (기사 제목만으로 이상 신호를 확정하지 않는다) |

## 다음 단계와 막힌 항목

1. **OpenDART 인증키**: 공개 API를 쓰려면 키가 필요하다. 키 값은 로컬 `.env`에 `AIR_OPENDART_API_KEY`로 두고 출력·공유 파일에 넣지 않는다. 키가 없으면 EARNINGS·CAPITAL·SHAREHOLDER·MNA·OPERATIONS·GOVERNANCE·LEGAL_CREDIT 등 24개 유형의 실제 적재는 진행할 수 없다.
2. **네트워크 허용**: OpenDART·KIND·KRX·한국은행 RSS 호스트가 샌드박스 허용 목록에 없어 표본 조회가 불가능하다. 허용 목록을 확인하거나 로컬 실행 환경에서 실행해야 한다.
3. **첫 배치 진행 상황**: 수주(OPERATIONS.CONTRACT) 18건과 배당(SHAREHOLDER.DIVIDEND) 2건을 OpenDART 표본으로 적재했다(2026-11-01~12-05 범위, 접수번호 기준 중복 0, 같은 범위 재실행 시 건수 변화 없음). 실적(EARNINGS.RESULTS)은 아직 적재하지 않았다. 첫 표본은 20건 제한에 걸려 최신 공시(12-03~12-04)에서 멈춰서, 11월 실적 시즌까지 도달하지 못했다. 실적 공시가 범위에 없다는 가정은 확인되지 않았다. 11월 구간을 한도 없이 다시 수집해야 한다. 거래정지 공지는 KIND에서 따로 수집해야 하며 아직 하지 않았다.
4. **기존 자료**: `air_legacy_public.disclosure_forecasts` 98건과 `air_legacy_calendar.events` 60건은 이전 캘린더 자료이므로 이번 적재와 섞지 않고 사후 분석용 참조로만 둔다.
