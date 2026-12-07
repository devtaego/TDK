# 시장·업종 반응 적재 계약

2026-12-06에 로컬 통합 DuckDB와 AIR Supabase 적재를 완료하고 검증했다. 모델 상태는 `exploratory`, 저장 상태는 `loaded_verified`다. 별점은 NULL이며 운영용 중요도 모델의 `published_at`을 활성화하지 않았다.

## 로컬 전체 분석 이력

파일은 `air-reaction/data/reactions.duckdb`다. 2021-12-05~2026-12-04의 발표 창 전체를 보존한다. 이전 Parquet·JSON과 입력 스냅샷도 유지한다.

| 테이블 | 행 수 | 내용 |
|---|---:|---|
| model_runs | 3 | 시장 자체, 업종 자체, 업종 시장조정 버전 |
| reaction_indices | 47 | 시장 2개와 업종·그룹 45개 |
| reaction_releases | 563 | 전체 발표 달력과 후속 확인 자료 |
| reaction_observations | 122,544 | 시각 확인 관측과 날짜 후보를 버전별로 보존 |
| reaction_profiles | 19,872 | 전체·단독·복합 및 pooled/training/validation 집계 |
| market_models | 95,805 | 업종·거래일별 사전 α·β와 추정 구간 |
| input_index_daily | 91,838 | 시장·업종 입력 스냅샷 |

`market_raw_*`, `sector_raw_*`, `sector_market_adjusted_*`에는 원래 관측·후보·프로필·비교일의 모든 필드를 보존했다. `reaction_release_responses` 뷰에서는 원 반응과 시장조정 반응을 같은 발표·업종·구간으로 연결한다. 날짜 후보나 산출 보류 레코드를 계산 완료한 독립 표본으로 세지 않는다.

## Supabase 서비스 저장

프로젝트는 AIR(`aoltrwcziuyhdhdsztbq`)다. 개별 발표와 회차별 반응은 기존 보관 정책에 맞춰 **발표일 기준 2025-12-05~2026-12-04**를 저장했다. 집계 프로필은 **5년 분석 이력 기반의 pooled 결과**를 저장하며, training/validation 세부 프로필과 모든 비교일·사전 모형은 로컬에 둔다.

| 테이블 | 행 수 | 내용 |
|---|---:|---|
| air.impact_model_runs | 3 | 저장을 검증한 탐색적 연구 모델 |
| air.index_reaction_indices | 47 | 현재 공식 명칭과 시장 연결 |
| air.index_reaction_releases | 112 | 최근 1년 발표 묶음과 시각 근거 |
| air.index_reaction_profiles | 6,624 | 5년 기준 전체·단독·복합 집계 |
| air.index_reaction_observations | 22,816 | 최근 1년 회차별 반응 및 날짜 후보 |
| air.index_reaction_batches | 246 | 중복 방지용 적재 영수증 |

회차별 22,816건은 시각 확인 레코드 18,032건과 날짜 후보 4,784건이다. 시장 자체 496건, 업종 자체 11,160건, 시장조정 11,160건으로 나뉜다. 이 수치는 지수·분석 구간·버전을 포함한 저장 레코드 수이며 독립 발표 횟수가 아니다. 유효하지 않은 비교일·모형 등으로 계산하지 못한 값은 NULL과 사유를 유지한다.

기존 `event_sector_impact_profiles`, `event_instrument_impacts`는 운영용 사건·종목 중요도 체계다. 이번 관측 반응을 검증된 점수나 개별 종목 영향으로 위장해 넣지 않고, 시장과 업종을 함께 표현하는 `index_reaction_*` 테이블에 저장했다. 기존 공식 사건·수치·원문은 수정하지 않았다.

## 조회 예시

```sql
-- 5년 이력 중 전체 ECOS 중복을 제외한 1일 집계
select analysis_kind, index_code, name, family,
       sample_count, reaction_multiple, ci95_low, ci95_high,
       paired_raw_multiple, estimate_status
from air.index_reaction_summary
where horizon_days = 1
  and cohort = 'without_other_ecos_in_window'
  and split = 'pooled'
order by index_code, family, analysis_kind;

-- 최근 1년의 발표별 자체 반응과 시장조정 반응을 나란히 조회
select name, title, release_date, event_date, horizon_days,
       raw_return, raw_reaction_multiple,
       market_adjusted_car, market_adjusted_reaction_multiple,
       paired_raw_multiple, raw_status, adjusted_status
from air.index_reaction_release_responses
where eligible_point_estimate and ecos_isolated
order by release_date desc, index_code, horizon_days;
```

`market_raw`는 코스피·코스닥 자체 반응, `sector_raw`는 업종 자체 반응, `sector_market_adjusted`는 사전 시장모형 대비 AR/CAR다. 조정 전후를 같은 표본으로 비교할 때는 조정 프로필의 `paired_raw_multiple`을 사용한다. `ecos_isolated`는 수집된 국내 ECOS 달력 내 단독임을 뜻하며 미국 발표·기업 뉴스까지 없다는 의미는 아니다.

새 테이블은 RLS를 활성화하고 일반 클라이언트 접근을 부여하지 않은 서버용 저장소다. 조회 뷰는 `security_invoker`로 생성했다. 프런트엔드 공개나 알림 발송을 활성화한 작업은 아니다.

## 검증·재적재 근거

- 로컬·서버 프로필 및 회차별 레코드 해시와 건수를 전수 대조했다.
- 프로필·관측 배치를 재실행해 신규 0건과 중복 방지를 확인했다.
- 기존 사건 131건, 공식 사실 127건, 출처 문서 308건을 보존했다. 공식 사실의 전후 해시도 일치했다.
- `data/storage/local-verification.json`, `supabase-verification.json`, `supabase-load-receipts.json`, `completion.json`이 증거다.
- `prepare_storage.py`는 로컬 통합 DB와 반복 가능한 SQL 배치를 만든다. 이 명령만 실행했다고 클라우드 적재가 완료된 것은 아니며 실제 실행 영수증과 검증을 확인한다.
