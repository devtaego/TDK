# shared — 여러 흐름이 쓰는 수집 모듈

| 폴더 | 무엇을 받나 | 누가 쓰나 |
|---|---|---|
| `ecos-indicators/` | 한국은행 ECOS 거시지표 값 | 흐름 3 (발표값 대조), `analysis/event-reaction` |
| `disclosure/` | DART 공시 목록, DART 웹 공시 시각(분 단위, KIND 시드 포함), KIND 공시 예정일 | 흐름 2 (공시 일정), 흐름 3 (공시 사건) |
| `market-data/` | 키움 일봉·분봉·업종지수·종목 목록 | 흐름 5, 흐름 6, `analysis/event-reaction` |
| `universe/` | 종목 마스터, 거래일 캘린더 | **미구현.** 사실상 모든 흐름의 전제 |

## 2026-12-06 적재 상태

`universe` 의 종목 마스터·업종 엔티티·섹터 분류는 **운영 DB 에 적재 완료**다
(업종 45 / 종목 2,782 / 분류 2,680) → [`universe/README.md`](universe/README.md).

DuckDB 위치는 `AIR_DUCKDB_ROOT` 가 정한다. 각 폴더 README 의 'DuckDB 위치' 절을 본다.
