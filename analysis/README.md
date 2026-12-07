# analysis — 오프라인 분석

DuckDB와 Parquet에서 계산하고, **검증을 통과한 결과만 버전을 붙여 Supabase에 발행**한다. 서비스가 이 코드를 직접 호출하지 않는다.

| 폴더 | 산출물 | 쓰는 곳 |
|---|---|---|
| `event-reaction/` | 사건 유형 × 섹터 반응 = **사건 중요도** | 흐름 4의 분자 |

이상치 파라미터 검증(`run_validation.py`)도 오프라인 분석이지만, 운영 판정 코드와 같은 패키지를 쓰므로 [`flows/05-anomaly-daily`](../flows/05-anomaly-daily)에 함께 둔다.
