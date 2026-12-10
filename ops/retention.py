"""보존 정책 실행. 허용 목록에 있는 표만 지운다.

왜 허용 목록인가
    표 이름을 인자로 받는 범용 삭제 스크립트는 사고가 난다. 이 파일에 적힌 표만
    지울 수 있고, 그 밖의 이름을 주면 **거부한다.** 사건 원장은 영구 보존이다.

정책 (docs/02-data-placement.md)
    알림 발송 이력   90일
    이상치 신호      1년
    포트폴리오       30일
    운영 기록        90일

지우기 전에 내보낸다
    이상치 신호는 나중에 기준을 다시 산정할 때 쓸 자료다. 운영 로그는 그냥 지운다.
    `export_before_delete` 가 True 인 표는 내보내기 경로를 받지 못하면 **멈춘다.**

쓰는 법
    python retention.py --dry-run                 무엇을 지울지만 센다
    python retention.py --export-dir ./archive    내보내고 지운다
    python retention.py --only anomaly_signals    한 표만

이 스크립트는 SQL 을 만들어 낸다. 실행은 DB 연결이 있는 쪽에서 한다 (--emit-sql).

**확인이 남은 것**: 아래 시각 컬럼 중 `notification_deliveries.created_at` 과
`anomaly_signals.judged_at` 은 마이그레이션 13 에서 직접 만든 것이라 확실하다.
`portfolio_snapshots.captured_at`, `collection_runs.started_at`,
`processing_errors.occurred_at` 은 **실제 컬럼명을 대조하지 못했다.** 틀리면
`count_sql` 이 먼저 오류를 내고 멈추므로 잘못 지우는 일은 없다. 처음 돌릴 때
`--dry-run --emit-sql` 로 조회문부터 실행해 확인한다.
"""
import argparse
import json
from dataclasses import dataclass
from pathlib import Path

#: 절대 지우지 않는다. 사건 원장과 분류 기준.
NEVER_DELETE = (
    "events", "event_versions", "event_evidence", "event_facts",
    "source_documents", "instruments", "entities", "event_types",
    "instrument_classifications",
)


@dataclass(frozen=True)
class Policy:
    table: str
    time_column: str
    keep_days: int
    export_before_delete: bool
    note: str


#: 지울 수 있는 표. 여기 없는 이름은 거부한다.
POLICIES = (
    Policy("notification_deliveries", "created_at", 90, False,
           "발송 이력. 운영 로그라 내보내지 않는다"),
    Policy("anomaly_signals", "judged_at", 365, True,
           "이상치 신호. 기준 재산정에 쓰므로 반드시 내보낸다"),
    Policy("anomaly_runs", "finished_at", 365, False,
           "판정 실행 기록 (마이그레이션 31). anomaly_holds 는 on delete cascade 로 함께 지워진다"),
    Policy("portfolio_snapshots", "captured_at", 30, False,
           "포트폴리오 스냅샷. positions 는 on delete cascade 로 함께 지워진다"),
    Policy("collection_runs", "started_at", 90, False,
           "수집 실행 기록. collection_checkpoints 가 성공 실행을 참조하므로 "
           "참조된 행은 외래키가 막는다 — 그것이 의도다"),
    Policy("processing_errors", "occurred_at", 90, False,
           "처리 오류 로그"),
)

BY_TABLE = {p.table: p for p in POLICIES}


class NotAllowed(Exception):
    """허용 목록에 없는 표. 지우지 않는다."""


def policy_for(table: str) -> Policy:
    name = (table or "").strip()
    if name in NEVER_DELETE:
        raise NotAllowed(
            f"'{name}' 은 **삭제 금지** 표다. 사건 원장과 분류 기준은 영구 보존한다.")
    if name not in BY_TABLE:
        raise NotAllowed(
            f"'{name}' 은 보존 정책에 없다. 지울 수 있는 표: {', '.join(sorted(BY_TABLE))}\n"
            f"새 표를 지우려면 retention.py 의 POLICIES 에 먼저 추가한다.")
    return BY_TABLE[name]


def count_sql(p: Policy) -> str:
    return (f"select count(*) as rows_to_delete from air.{p.table}\n"
            f" where {p.time_column} < now() - interval '{p.keep_days} days';")


def export_sql(p: Policy) -> str:
    """내보내기용 조회. 실제 파일 쓰기는 호출 쪽에서 한다."""
    return (f"select * from air.{p.table}\n"
            f" where {p.time_column} < now() - interval '{p.keep_days} days'\n"
            f" order by {p.time_column};")


def delete_sql(p: Policy) -> str:
    return (f"delete from air.{p.table}\n"
            f" where {p.time_column} < now() - interval '{p.keep_days} days';")


def plan(tables=None, export_dir: Path | None = None) -> list[dict]:
    """실행 계획을 만든다. 내보내기가 필요한데 경로가 없으면 멈춘다."""
    names = list(tables) if tables else [p.table for p in POLICIES]
    steps = []
    for name in names:
        p = policy_for(name)
        if p.export_before_delete and export_dir is None:
            raise SystemExit(
                f"'{p.table}' 은 지우기 전에 내보내야 한다 ({p.note}).\n"
                f"--export-dir 를 주세요.")
        steps.append({
            "table": p.table,
            "keep_days": p.keep_days,
            "time_column": p.time_column,
            "note": p.note,
            "count_sql": count_sql(p),
            "export_sql": export_sql(p) if p.export_before_delete else None,
            "export_path": (str(export_dir / f"{p.table}.parquet")
                            if p.export_before_delete and export_dir else None),
            "delete_sql": delete_sql(p),
        })
    return steps


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", action="append", help="이 표만 (여러 번 줄 수 있다)")
    ap.add_argument("--export-dir", type=Path, help="내보내기 폴더")
    ap.add_argument("--dry-run", action="store_true", help="계획만 출력")
    ap.add_argument("--emit-sql", type=Path, help="실행용 SQL 을 이 파일에 쓴다")
    args = ap.parse_args()

    steps = plan(args.only, args.export_dir)

    print("보존 정책 계획")
    for s in steps:
        print(f"  air.{s['table']}: {s['time_column']} 기준 {s['keep_days']}일 보관")
        print(f"    {s['note']}")
        if s["export_path"]:
            print(f"    내보내기 → {s['export_path']}")
    if args.dry_run:
        print("\n--dry-run: 아무것도 지우지 않았다. 건수는 count_sql 을 돌려 확인한다.")

    if args.emit_sql:
        lines = ["-- 보존 정책 실행 SQL (retention.py 생성)",
                 "-- 내보내기가 필요한 표는 내보낸 뒤에 delete 를 돌린다.", ""]
        for s in steps:
            lines += [f"-- {s['table']}: {s['note']}", s["count_sql"], ""]
            if s["export_sql"]:
                lines += [f"-- 먼저 내보낸다 → {s['export_path']}", s["export_sql"], ""]
            lines += [s["delete_sql"], ""]
        args.emit_sql.parent.mkdir(parents=True, exist_ok=True)
        args.emit_sql.write_text("\n".join(lines), encoding="utf-8")
        print(f"\nSQL: {args.emit_sql}")

    print("\n삭제 금지:", ", ".join(NEVER_DELETE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
