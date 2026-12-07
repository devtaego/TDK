# ops — 운영 배치

## retention.py — 보존 정책 실행

정책은 `docs/02-data-placement.md` 에 있다. 이 스크립트가 그것을 집행한다.

| 표 | 기준 컬럼 | 보관 | 내보내기 |
|---|---|---:|---|
| `notification_deliveries` | `created_at` | 90일 | 안 함 (운영 로그) |
| `anomaly_signals` | `judged_at` | 365일 | **필수** (기준 재산정에 쓴다) |
| `portfolio_snapshots` | `captured_at` | 30일 | 안 함 |
| `collection_runs` | `started_at` | 90일 | 안 함 |
| `processing_errors` | `occurred_at` | 90일 | 안 함 |

### 허용 목록 방식

표 이름을 인자로 받지 **않는다.** 위 5개만 지울 수 있고, 그 밖의 이름을 주면 거부한다.
범용 삭제 스크립트는 사고가 난다.

**삭제 금지** (주면 "삭제 금지 표" 라고 거부한다):
`events`, `event_versions`, `event_evidence`, `event_facts`, `source_documents`,
`instruments`, `entities`, `event_types`, `instrument_classifications`

### 쓰는 법

```bash
python retention.py --dry-run --emit-sql plan.sql   # 계획과 SQL 만 만든다
python retention.py --export-dir ./archive          # 내보내고 지운다
python retention.py --only anomaly_signals --export-dir ./archive
```

`anomaly_signals` 는 `--export-dir` 없이 돌리면 **멈춘다.** 지우기 전에 내보내야 하는 자료다.

### 확인이 남은 것

`portfolio_snapshots.captured_at`, `collection_runs.started_at`, `processing_errors.occurred_at`
세 컬럼의 **실제 이름을 대조하지 못했다.** 틀리면 `count_sql` 이 먼저 오류를 내고 멈추므로
잘못 지울 일은 없다. 처음 돌릴 때 `--dry-run --emit-sql` 로 조회문부터 실행해 확인한다.

### 실행 주기

월 1회로 시작한다. 데이터가 적어 더 자주 돌릴 이유가 없다.
실행 기록은 `collection_runs` 에 남긴다 (몇 행을 지웠는지가 남아야 한다).

### 런너

아직 정해지지 않았다. 흐름 3 트리거·일정 수집과 같은 런너를 쓴다 →
[`../docs/07-open-items.md`](../docs/07-open-items.md) D8.
