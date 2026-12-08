# AIR Supabase 구조 (스키마 `air`)

조회 기준: 2026-12-06 (KST). 프로젝트 ID `aoltrwcziuyhdhdsztbq`. 건수는 `count(*)` 정확값이다.
RLS는 `air` 스키마 전 테이블에서 켜져 있다. 일반 클라이언트(anon, authenticated)에는 접근이 막혀 있고, 정책은 `exposure_results`, `portfolio_snapshots`, `positions`의 본인 조회 3개뿐이다.

## 1. 테이블 목록과 건수

### 사건·문서
| 테이블 | 건수 | 역할 |
|---|---:|---|
| `event_types` | 53 | 사건 유형 코드 (`type_code`, `family_code`, `label_ko`) |
| `events` | 131 | 실제 사건 한 건 (`case_key`, `parent_event_id`, `merged_into_event_id`, `bok_schedule_key`) |
| `event_versions` | 140 | 사건의 버전 이력 (`stage`, 예정일·공개시각·알림 시각 등) |
| `source_documents` | 308 | 원문 메타데이터 (출처, URL, 공개시각, 해시, `raw_ref`) |
| `event_evidence` | 140 | 문서와 사건 버전의 연결 (`novelty`: first_report, confirmation, context 등) |
| `event_facts` | 127 | 공식 수치·문장 (`metric_code`, `value_number`, `available_at`) |
| `event_targets` | 87 | 사건의 영향 대상 (종목·기업) |
| `event_review_queue` | 85 | 사람이 확인할 후보 (`reason_code`, `status`) |
| `entities` | 103 | 기업·기관 (`entity_kind`, `namespace`, `canonical_code`) |
| `instruments` | 83 | 상장 종목 (`symbol`, `listing_venue`, `asset_type`) |
| `instrument_classifications` | 0 | 종목의 시점별 섹터 분류 (아직 비어 있음) |

### 수집 운영
| 테이블 | 건수 | 역할 |
|---|---:|---|
| `source_registry` | 9 | 출처 목록 (`source_code`, `collection_method`, `terms_url`, `enabled`) |
| `collection_runs` | 22 | 수집 실행 기록 |
| `collection_checkpoints` | 5 | 출처별 마지막 성공 위치 (`cursor`) |
| `processing_queue` | 40 | 문서 처리 작업 대기열 (lease 방식) |
| `processing_errors` | 5 | 처리 오류 |

### 거시지표 (ECOS·발표문)
| 테이블 | 건수 | 역할 |
|---|---:|---|
| `economic_series` | 39 | ECOS 계열 정의 (`series_id`, `type_code`, `definition` JSON) |
| `economic_observations` | 693 | ECOS 관측값, 2025-12-05~2026-12-04 (`period_key`, `value`, `content_hash`) |
| `economic_observation_events` | 8 | 관측값과 사건 버전의 연결 |
| `ecos_service_batches` | 8 | ECOS 적재 영수증 (`batch_hash`, `receipt`) |
| `economic_release_rounds` | 104 | 발표 회차 (`release_key`, `family`, `period_key`, `release_stage`) |
| `economic_release_values` | 248 | 발표문에서 추출한 수치 (`metric_code`, `value`, `comparison_status`) |
| `economic_release_times` | 36 | 발표 시각 (`release_at`, `time_precision`, `time_kind`) |

`time_kind`가 `yonhap_first_bulletin_proxy`인 행은 연합뉴스 1보 시각을 대용으로 쓴 것이다. 실제 최초 발표 시각을 증명한 값이 아니다.

### 업종 반응 분석 결과
| 테이블 | 건수 | 역할 |
|---|---:|---|
| `index_reaction_indices` | 47 | 지수 정의 (시장지수 2개 + 업종·그룹 45개) |
| `index_reaction_releases` | 112 | 분석 대상 발표 (`calendar_key`, `release_date`, `mapping_certainty`) |
| `index_reaction_observations` | 45,632 (12-06 실행 22,816 + 12-07 실행 22,816) | 발표별·지수별 반응값 (수익률, CAR, 시장조정 배율, 추정 상태) |
| `index_reaction_profiles` | 15,456 (12-06 실행 6,624 + 12-07 실행 8,832, 코호트 4종) | 집계 프로필 (`sample_count`, `reaction_multiple`, `ci95`, `stars`) |
| `index_reaction_batches` | 508 | 적재 배치 영수증 (`import_kind`, `expected_rows`) |
| `impact_model_runs` | 7 (반응 분석 12-06 3 + 12-07 3, 발행 1) | 분석 실행 버전 (`model_version`, `artifact_ref`, `published_at`) |

`stars`는 현재 전부 NULL이다. 별점 보정은 아직 하지 않았다.

### 반응 분석과 발행의 두 계층

키가 다르다. 헷갈리기 쉬운 지점이다.

| 계층 | 테이블 | 키 | 건수 |
|---|---|---|---:|
| 분석 | `index_reaction_profiles` | `(model_run_id, index_code, **family**, horizon_days, cohort, split)` | 15,456 |
| 발행 | `event_sector_impact_profiles` | `(model_run_id, **type_code**, sector_id, variant_key, reaction_scope, horizon, benchmark_code)` | 0 |

family 12종이 `type_code` 7종으로 접히므로, 발행할 때 family 를 `variant_key` 에 담아 행을 나눈다.
매핑과 변환 규칙은 `analysis/event-reaction/family_type_map.json` 이다.

`horizon` 은 `'30m','close','1d','2d','3d'` 를 받는다 (마이그레이션 14로 `'2d'` 추가). 분석이 내는 것은 `1d`(AR)와 `2d`(CAR) 둘이다.

**`sector_kind` 는 `'sector'` 로 고정된 생성 컬럼이다.** `(sector_id, sector_kind)` 복합 외래키가 `entities(entity_id, entity_kind)` 를 가리키므로, 발행 프로필은 `entity_kind='sector'` 인 엔티티만 참조할 수 있다. `instruments.issuer_kind`(`'issuer'` 고정)와 같은 방식으로 **잘못된 종류를 가리키는 것을 DB가 막는다.** 현재 `entities` 에 업종은 0건이다.

### 알림 (마이그레이션 12·13, 2026-12-06 적용 · 전부 0건)

| 테이블 | 건수 | 내용 |
|---|---:|---|
| `anomaly_signals` | 0 | 이상치 알림 후보 + 판정 근거 15컬럼 |
| `alert_states` | 0 | 히스테리시스 ARMED/TRIGGERED (종목 × 방향 × 기준판) |
| `notification_preferences` | 0 | 사용자 알림 설정. `enabled` 기본 false |
| `notification_preference_history` | 0 | 설정 변경 이력 |
| `notification_deliveries` | 0 | 발송 이력. 중복 발송 방지의 기준 |
| `watchlists` / `watchlist_items` | 0 / 0 | 관심 종목 |

`anomaly_signals`·`alert_states` 는 RLS 를 켜고 정책을 두지 않았다 (서버 측 연결만 접근).

**장중 이상치 (마이그레이션 21, 2026-12-07 적용 · 0건).** `intraday_thresholds` (param_version × 규모군 × 시간대 구간 → k, 24행/판),
`intraday_baselines` (종목 × data_asof × param_version, β·σ·슬롯 77개 `slot_center`/`slot_scale` 배열, 30일 보관),
`anomaly_signals` 에 `signal_scope`('close'|'intraday')·`bar_time`·`time_bucket`·`baseline_asof` 추가. 장중 알림은 param_version 이 `intraday-v4b-…` 라
기존 unique 키가 하루 종목당 방향별 1회를 지킨다. 쓰는 코드: `flows/06-anomaly-intraday/supabase_io.py`. 18(`anomaly_signals.beta`)도 같은 날 함께 적용했다.
나머지 셋은 본인 것만 읽는 SELECT 정책이 있다.

### 유니버스·중요도 (2026-12-06 적재)

| 테이블 | 건수 | 내용 |
|---|---:|---|
| `entities` | 148 | 발행인 103 + **업종 45** (`entity_kind='sector'`, `namespace='KRX_SECTOR_INDEX'`) |
| `instruments` | 2,782 | 보통주 2,757 + 리츠·인프라 25. **ETF 1,554건은 알림 정책 결정 전이라 미적재** |
| `instrument_classifications` | 2,680 | 종목 → 업종. 44업종, `scheme='KRX_SECTOR_INDEX'`, `valid_from=2026-12-06` |
| `impact_model_runs` | 7 | 반응 분석 12-06 3 + 12-07 3 + **발행 1** (`combined-stars-v1`). 조회 뷰는 분석 시점이 가장 늦은 실행(12-07)을 쓴다 |
| `event_sector_impact_profiles` | 3,240 | 결합 중요도. ready 684 / research_prior 2,047 / low_sample 509 |
| `index_reaction_profiles.stars` | 1,402 | 실증 별점 (★3 104 / ★2 476 / ★1 822, 보류 5,222). **마이그레이션 23 적용 시 비우고 잠근다 (반응성 별점 폐기, 2026-12-08)** |

| `event_instrument_impacts` | 2,680 | 종목 중요도. 예정 금통위(2027-01-14) 1건 시범 적재 |

### 미사용 (구조만 있고 데이터 0건)
`portfolio_snapshots`, `positions`, `exposure_results`, `exposure_items`, `alert_outbox`

이 테이블들은 점수 발행과 고객 알림을 위한 자리다. 아직 실데이터가 없다.

## 2. 뷰와 함수
- 뷰: `economic_observations_latest`, `index_reaction_summary`, `index_reaction_release_responses`
- 함수: `sync_bok_schedule(batch jsonb)`, `sync_ecos_observations(batch jsonb)`, `sync_official_macro_releases(batch jsonb)`, `sync_priority_release_times(batch jsonb)`
  - 모든 적재는 이 함수를 거친다. 같은 키·같은 내용이면 중복을 만들지 않고, 값이 바뀌면 새 버전을 만든다.

## 3. 주요 관계
- `events` 1 : N `event_versions`
- `event_versions` 1 : N `event_evidence` → `source_documents`
- `event_versions` 1 : N `event_facts`, `event_targets` → `instruments` / `entities`
- `economic_series` 1 : N `economic_observations`
- `economic_release_rounds` 1 : N `economic_release_values`
- `index_reaction_releases` ↔ `index_reaction_observations` (`calendar_key`) → `index_reaction_profiles`

## 4. 주의
- `event_types`는 53개다. 초기 51개에 국제수지·통화유동성 2개를 더했다.
- `source_documents`가 308인데 `event_evidence`는 140이다. 연결되지 않은 문서가 있다는 뜻이며, 검토가 필요하다.
- `events`, `event_versions` 같은 테이블에 옛 캘린더 데이터는 없다. 옛 데이터는 `air_legacy_calendar`, `air_legacy_public` 스키마로 옮겨 두었다. 신규 집계에서는 제외한다.
- 점수·알림 테이블은 비어 있다. 개발 시 이 테이블들을 채우는 로직이 필요하다.
