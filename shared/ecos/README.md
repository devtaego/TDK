# shared/ecos-indicators — ECOS 거시지표 값 수집

**발표 일정이나 발표 시각이 아니라 지표 값을 받는다.** 일정은 흐름 2, 발표 시각은 흐름 3이다.

## 실행
```powershell
# air-ecos/.env 에 ECOS_API_KEY 를 한 번 설정한다 (--prompt-key 는 1회용 입력)
python collect_indicators.py                                  # 39계열
python collect_indicators.py --series KR_CPI_INDEX KR_GDP_QOQ  # 대상 좁히기
python verify_collection.py
python air_ecos_collect.py --start 2026-11-25 --end 2026-12-04 --output <로컬 data>   # 기준금리 전용 (실호출)
python -m unittest discover -p 'test_*.py' -q
```
결과는 `data/runs/<run_id>/`에 원본 응답 JSON, 해당 실행의 Parquet, `manifest.json`, 최근 1년 `service-batch.json`, `service.sql`로 저장된다.
적용 후 `python record_service_result.py <data/runs/run_id>`로 영수증을 반영한다.

**ECOS 인증 URL에는 키가 포함된다.** URL과 원래 네트워크 예외를 그대로 로그에 남기지 않는다.

## 수집 범위
- 39계열, 2021-12-05~2026-12-04, 관측 3,594건 (로컬). Supabase에는 **최근 1년 693건만**
- 범주별: 고용 590, 생산·무역 412, 소비 237, 성장 175, 물가 119, 주택 118, 재고 118, 기준금리 1,825
- `air_ecos_collect.py`는 통계표 `722Y001`, 항목 `0101000`, 주기 `D`로 고정된 **기준금리 전용**이다
- 기준금리 공식 결정문 PDF 40개로 날짜·수준·방향을 대조했다 (동결 25·인상 11·인하 4)
- `reference/` 재구성 자료: 일별 기준금리 1,826행, 회의 40건. **ECOS API 실수집 결과가 아니다**

## 검증 방식
`fetch_ecos`는 페이지당 최대 500행을 받고 코드·날짜·중복·페이지 수·값 형식을 검사한다.
`validate`는 일별 커버리지와 공식 값 일치를 확인한다. **마지막 요청 날짜 하나만 빠진 경우**에만 검증 종료일을 하루 줄인다. 중간 날짜 누락·추가 날짜·값 충돌은 실패시킨다.
기준금리의 일별 연속성 검사와 말단 하루 누락 예외를 **월별·분기별 지표에 그대로 적용하지 않는다.** 0과 음수의 유효성, 누락 규칙도 지표별로 정한다.

## 반드시 구분할 것
- **관측 대상 기간 ≠ 발표일.** 통계의 `TIME`을 사건의 공개시각으로 바꾸지 않는다
- 전년동월비 / 전월비, 명목 / 실질, 원계열 / 계절조정, 속보 / 잠정 / 확정
- **ECOS 최신 스냅샷 ≠ 발표 당시 수치.** 지금 받은 과거 값으로 당시 최초 발표값·시장 예상값을 확보했다고 하지 않는다
- 미발표는 `NULL`로 기록한다. 0으로 바꾸지 않는다 (예: 3분기 GNI)
- 2024년 국민계정 기준년 개편으로 2022 확정·2023 잠정의 당시 분기값은 **복원 불가**
- 사용자가 제외한 시장 컨센서스를 끼워 넣지 않는다. 실제치와 이전 값의 차이는 시장 예상 대비 차이와 다르다

## DuckDB 위치

`ecos.duckdb` 는 **전달하지 않는다.** 이 폴더의 코드는 모두 `create table if not exists` 라서
수집기가 DB를 스스로 만든다. 과거 수집 기록은 공유 폴더의 `parquet/ecos` 에 있다.

DB가 생길 위치는 `AIR_DUCKDB_ROOT` 가 정한다. 설정하지 않으면 이 폴더의 `data/` 에 만든다.
`prepare_macro_service.py` 와 `verify_*.py` 는 읽기 전용이라 DB가 없으면 안내하며 멈춘다 —
먼저 `collect_indicators.py` 로 수집한다.

## 캘린더 중요도 (2026-12-06 반영)

등록 39계열 전부에 별 1~3개를 연결했다. `series-registry.json`의
`importance_by_series` 또는 `calendar-importance-map.json`을 사용한다.
통계 정의의 정체성이 바뀌지 않도록 `definitions` 밖에 보관한다.

- 한국 원천: 영웅문4 [2082]의 인포맥스 캘린더. 2021-12-06~2026-12-06, 61개월, 1,625행, 지표 ID 26종.
- CPI·금리·고용·GDP·산업생산·소매판매: 3개. 무역·경상수지: 2개. PPI: 1개.
- 원지수·세부 항목에는 발표 묶음의 별점을 상속하고 `importance_basis`와 설명을 남겼다.
- GNI 4계열은 GDP 별 3개를 관련 지표 대용으로 표시했다. 주택가격 2계열은 사용자 선택에 따라 미국 FHFA 별 1개를 `cross_country_proxy`, 국가 `us`로 표시했다.
- `importance_stars`는 캘린더 중요도다. 시장 반응 분석의 기존 `stars`와 별도이며, 업종별 영향이나 당시 사용 가능했던 평가 이력을 뜻하지 않는다.
- 여러 발표가 겹치는 일별 묶음은 확정·가능 발표의 최대값이며, 확정·가능 최대값을 별도 컬럼에도 보관한다.

수집·분석 결과를 새로 만든 뒤 프로젝트 루트에서 실행한다. 주택가격 대용 선택은 다음 실행에도 유지된다.

```powershell
python dev-handoff/shared/ecos/apply_calendar_importance.py --data-root analysis-data
python dev-handoff/shared/ecos/audit_calendar_importance.py --data-root analysis-data
```

적용 대상은 ECOS 관측·공식 발표와 반응 분석의 사건·프로필·발표 묶음 210개 parquet,
329,064행이다. 시세, 비교군, 회귀모형, 원문 영수증은 대상이 아니다.
원래 값과 기존 `stars`의 동일성을 별도로 검증했다.
근거와 결과는 `analysis-data/evidence/importance/`, 적용 전 사본은 프로젝트의
`artifacts/importance-backup/`에 있다. 서비스 DB에는 쓰지 않았다.
