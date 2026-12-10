# db — Supabase 스키마

스키마 `air`. 현재 상태는 [docs/03-supabase-schema.md](../docs/03-supabase-schema.md)에 있다.

## migrations/
**이미 운영 DB에 적용되어 있다. 다시 실행하지 않는다.** 새 환경을 만들 때만 순서대로 적용한다.

| 파일 | 내용 |
|---|---|
| `00_air_schema_v1.sql` | 최초 18개 테이블, 사건 유형 51개, 소유자 정책 3개 |
| `01_ingestion_reconstructed.sql` | 수집·운영 테이블 6개 (`source_registry`, `collection_runs`, `collection_checkpoints`, `processing_queue`, `processing_errors`, `event_review_queue`). **원본이 아니다.** 원본 `air-supabase-v2-ingestion.sql`을 찾지 못해 2026-12-06에 운영 DB 정의에서 역생성했다 |
| `02_schedule_sync.sql` | `air.sync_bok_schedule()` |
| `03_schedule_bop_m2.sql` | 국제수지·통화유동성 유형 추가 |
| `04_schedule_cpi.sql` | CPI 일정 확장 |
| `05_economic_storage.sql` | `economic_series`, `economic_observations`, `sync_ecos_observations()` |
| `06_harden_service.sql` | 계약 검증·접근 제한 강화 |
| `07_link_rate_events.sql` | 기존 금리 사건에 ECOS 관측 연결 |
| `08_official_release_storage.sql` | `economic_release_rounds`, `economic_release_values` |
| `09_priority_release_times.sql` | `economic_release_times` |
| `10_yonhap_release_times.sql` | 연합뉴스 1보 시각 반영 |
| `11_index_reaction_storage.sql` | `index_reaction_*` 5개 + 뷰 2개 |
| `12_watchlists.sql` | **관심 종목** `watchlists`, `watchlist_items` + 소유자 RLS. 2026-12-06 운영 DB 적용 완료 |

**번호는 추정 순서다.** 실제 적용 순서를 보장하지 않는다. 운영 DB의 현재 스키마를 기준으로 대조한다.

`01`에 들어 있는 장치 하나는 기억할 만하다. `collection_checkpoints.last_run_status`는 항상 `'succeeded'`인 **생성 컬럼**이고, 이것이 `collection_runs(run_id, source_id, stream_key, mode, status)`를 가리키는 복합 외래키에 들어간다. 그래서 "체크포인트는 성공한 실행만 참조할 수 있다"를 DB가 강제한다. 실패한 실행으로는 체크포인트가 전진하지 못한다.

알림 테이블 5개(이상치 신호·히스테리시스 상태·사용자 설정·설정 이력·발송 이력)는 **마이그레이션 13으로 적용 완료**다 (2026-12-06).

이후 마이그레이션 (표에 미적용이라고 적은 것 빼고 적용 완료):

| # | 내용 |
|---|---|
| 14 | `horizon` 에 `'2d'` 추가 (CAR 2거래일). 프로필·종목영향·노출 세 테이블 |
| 15 | `index_reaction_profiles.stars` 잠금 해제. `CHECK (stars IS NULL)` → `1~3 또는 NULL` |
| 16 | `'ready'` 요건에서 `median_abs_car_bps` 제거 — **잘못된 집계에 근거했다** |
| 17 | **16을 되돌림.** 발행한 v4 실행은 별점 행 전부에 CAR 이 있어 완화가 필요 없었다 | `docs/07-open-items.md` D1~D3은 아직 미정이지만, `param_version` 이 키에 들어 있어 기준값이 바뀌어도 기존 행과 섞이지 않는다.
| 18 | **적용 (2026-12-07 저녁).** 문서에는 적용이라 적혀 있었지만 운영 DB 에 없어서 이때 적용했다. `anomaly_signals.beta` 추가 (시장모형 β, 판정 근거 15 → 16개) |
| 21 | **적용 (2026-12-07 저녁, 18 다음).** 장중 이상치 (흐름 6): `intraday_thresholds`(시간대×규모군 k), `intraday_baselines`(종목별 새벽 기준, 슬롯 77개 배열), `anomaly_signals` 에 `signal_scope`·`bar_time`·`time_bucket`·`baseline_asof`. 18 다음에 적용 |
| 19 | **적용 (2026-12-07).** `index_reaction_profiles.cohort` 에 `without_macro_and_disclosure_in_window` 허용 (섹터 공시 코호트, 최종 결과 묶음). 12-07 재분석본 적재 전에 적용 |
| 22 | 공시 반응 앱용 표 (`disclosure_reaction_cells`·`_stocks`·`_recent`). 별점 없이 배수·95% 구간·표본 수. **적용 (2026-12-08, Supabase 이력 22 → 22b → 22c).** 적재(`load_disclosure_reaction.py --execute`)는 아직 |
| 23 | **반응성 별점 제거 (2026-12-08 10:17 적용).** `index_reaction_profiles.stars` 비우고 잠금(15 이전), `event_sector_impact_profiles.importance_score` 비움 + `calendar_stars`·`calendar_is_proxy` 열, `ready` 조건에서 점수 제외, 종목 영향은 점수 없이 업종 프로필을 가리킬 수 있게. 적용 뒤 `publish_sector_impact.py` (`reaction-profile-v1`) |
| 31 | **적용 (2026-12-10, `apply_migration.ps1`).** 표 둘 다 service_role 읽기·판정 작업 연결 쓰기 확인. 판정 실행 기록 `anomaly_runs` · 보류 종목 `anomaly_holds` (흐름 5 `--publish` 가 올린다, 앱이 보류 종목·미실행 날을 자체 판정으로 대신). 새 표만 만들고 기존 표는 바꾸지 않는다. 적용: `powershell -ExecutionPolicy Bypass -File db\apply_migration.ps1 -File 31_anomaly_runs_holds.sql -Expect air.anomaly_runs,air.anomaly_holds` (판정 작업과 같은 암호화 연결, 연결 문자열은 출력하지 않는다). |

## queries/
운영 점검용 조회다. 쓰기를 하지 않는다.

| 파일 | 용도 |
|---|---|
| `verify_yonhap_service.sql` | 연합뉴스 시각 적재 상태 |

## 적재 방식
모든 적재는 `sync_*(jsonb)` 함수를 거친다. 같은 키·같은 내용이면 중복을 만들지 않고, 값이 바뀌면 새 버전을 만든다. 같은 실행을 재적용하면 `already_applied=true`를 돌려준다.

## 주의
- `collection_checkpoints.last_run_status`는 **생성 컬럼**이다. INSERT/UPDATE 대상에 포함하지 않는다
- 전 테이블 RLS가 켜져 있다. 일반 클라이언트 접근은 막혀 있다
- 옛 캘린더 데이터는 `air_legacy_calendar`, `air_legacy_public` 스키마로 옮겼다. 신규 집계에서 제외한다
- DB 변수: 뉴스 `AIR_DATABASE_URL`, 일정 `AIR_SCHEDULE_DATABASE_URL`. 바꿔 쓰지 않는다
