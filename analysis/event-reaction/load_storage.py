"""반응 분석 발행 배치를 운영 DB(Supabase)에 적재하고 서버에서 검증한다.

순서: prepare_storage.py → verify_storage.py → **load_storage.py** → complete_storage.py

- 배치는 $AIR_REACTION_ROOT/storage/batches/*.sql (prepare_storage.py 가 만든다).
  load-manifest.json 의 SHA-256 과 다른 파일은 실행하지 않는다.
- 배치는 전부 INSERT ... ON CONFLICT DO NOTHING 이라 다시 돌려도 중복이 생기지 않는다.
- 연결 문자열은 환경변수 AIR_REACTION_DATABASE_URL 로만 받는다. 출력하지 않는다.
- 적재 뒤 서버에서 실행별 건수, 레코드 해시 묶음(md5), 적재 영수증, 조회 뷰 행 수, 기존 사건·문서·사실이
  그대로인지 확인한다. 전부 맞을 때만 supabase-verification.json, verified-model-runs.json 을 쓴다
  (complete_storage.py 의 입력).

    $env:AIR_REACTION_DATABASE_URL = "<Supabase 연결 문자열>"
    python load_storage.py            # 적재 + 검증
    python load_storage.py --verify-only
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path

from analyze_daily import KST, write_json
from reaction_paths import reaction_root

CORE_SQL = """select (select count(*) from air.events),
                     (select count(*) from air.source_documents),
                     (select count(*) from air.event_facts),
                     (select md5(coalesce(string_agg(f::text, '' order by f::text), '')) from air.event_facts f)"""


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def connect():
    url = os.environ.get("AIR_REACTION_DATABASE_URL")
    if not url:
        raise SystemExit("AIR_REACTION_DATABASE_URL 을 설정하세요 (Supabase AIR 프로젝트 연결 문자열). 값은 출력하지 않는다.")
    try:
        import psycopg
    except ImportError:
        raise SystemExit("pip install \"psycopg[binary]\" 가 필요합니다.")
    return psycopg.connect(url, connect_timeout=15)


def core(cur):
    cur.execute(CORE_SQL)
    e, d, f, h = cur.fetchone()
    return {"events": e, "source_documents": d, "event_facts": f, "event_facts_md5": h}


def load(conn, root, manifest):
    receipts = []
    for i, b in enumerate(manifest["batches"], 1):
        path = root / "batches" / Path(b["path"]).name
        if sha256(path) != b["sha256"]:
            raise SystemExit(f"배치 파일이 준비 때와 다릅니다: {path.name}. prepare_storage.py 를 다시 돌리세요.")
        with conn.cursor() as cur:
            cur.execute(path.read_text(encoding="utf-8"))
            kind, attempted, inserted, batch_hash = cur.fetchone()
        conn.commit()
        if batch_hash != b["batch_hash"] or attempted != b["rows"]:
            raise SystemExit(f"영수증이 다릅니다: {path.name}")
        receipts.append({"file": path.name, "kind": kind, "attempted": attempted, "inserted": inserted, "batch_hash": batch_hash})
        if i % 20 == 0 or i == len(manifest["batches"]):
            print(f"[{i}/{len(manifest['batches'])}] {kind} 시도 {attempted} / 신규 {inserted}")
    return receipts


def verify(conn, manifest, expected, core_before):
    runs = [d["model_run_id"] for d in manifest["datasets"]]
    checks = {}
    with conn.cursor() as cur:
        cur.execute("select count(*) from air.impact_model_runs where model_run_id = any(%s::uuid[])", (runs,))
        checks["runs"] = {"expected": len(runs), "actual": cur.fetchone()[0]}
        cur.execute("""select model_run_id::text, count(*) from air.index_reaction_profiles
                       where model_run_id = any(%s::uuid[]) group by 1""", (runs,))
        checks["profiles_by_run"] = {"expected": manifest["service_profile_counts_by_run"], "actual": dict(cur.fetchall())}
        cur.execute("""select model_run_id::text, count(*) from air.index_reaction_observations
                       where model_run_id = any(%s::uuid[]) group by 1""", (runs,))
        checks["observations_by_run"] = {"expected": manifest["service_observation_counts_by_run"], "actual": dict(cur.fetchall())}
        cur.execute("""select md5(string_agg(record_hash, '' order by concat_ws('|',model_run_id,index_code,family,
                         horizon_days::text,cohort,split) collate "C")) from air.index_reaction_profiles
                       where model_run_id = any(%s::uuid[])""", (runs,))
        checks["profiles_md5"] = {"expected": expected["profiles"]["md5"], "actual": cur.fetchone()[0]}
        cur.execute("""select md5(string_agg(record_hash, '' order by concat_ws('|',model_run_id,calendar_key,index_code,
                         horizon_days::text,event_date::text,scenario) collate "C")) from air.index_reaction_observations
                       where model_run_id = any(%s::uuid[]) and release_date between %s and %s""",
                    (runs, manifest["service_start"], manifest["service_end"]))
        checks["observations_md5"] = {"expected": expected["observations"]["md5"], "actual": cur.fetchone()[0]}
        cur.execute("select count(*) from air.index_reaction_batches where batch_hash = any(%s)",
                    ([b["batch_hash"] for b in manifest["batches"]],))
        checks["batch_receipts"] = {"expected": manifest["batch_count"], "actual": cur.fetchone()[0]}
        cur.execute("select count(*) from air.index_reaction_release_responses")
        checks["wide_view_rows"] = {"expected": expected["expected_wide_view_rows"], "actual": cur.fetchone()[0]}
        cur.execute("""select count(distinct adjusted_model_run_id) filter (where adjusted_model_run_id = any(%s::uuid[])),
                              count(distinct raw_model_run_id) filter (where raw_model_run_id = any(%s::uuid[]))
                       from air.index_reaction_release_responses""", (runs, runs))
        adj, raw = cur.fetchone()
        checks["view_uses_new_runs"] = {"expected": [1, 2], "actual": [adj, raw]}
        checks["core_unchanged"] = {"expected": core_before, "actual": core(cur)}
    passed = all(v["expected"] == v["actual"] for v in checks.values())
    return passed, checks, runs


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    root = reaction_root() / "storage"
    manifest = json.loads((root / "load-manifest.json").read_text(encoding="utf-8"))
    expected_path = root / "expected-server-verification.json"
    if not expected_path.exists():
        raise SystemExit("verify_storage.py 를 먼저 돌리세요 (expected-server-verification.json 이 없다).")
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    with connect() as conn:
        with conn.cursor() as cur:
            core_before = core(cur)
        conn.commit()
        if not args.verify_only:
            receipts = load(conn, root, manifest)
            write_json(root / "supabase-load-receipts.json",
                       {"loaded_at": datetime.now(KST).isoformat(), "batches": len(receipts),
                        "inserted": sum(r["inserted"] for r in receipts), "receipts": receipts})
        passed, checks, runs = verify(conn, manifest, expected, core_before)
    now = datetime.now(KST).isoformat()
    write_json(root / "supabase-verification.json",
               {"status": "passed" if passed else "failed", "verified_at": now, "checks": checks})
    for name, c in checks.items():
        print(("OK  " if c["expected"] == c["actual"] else "FAIL") + f" {name}: {c['actual']}")
    if not passed:
        raise SystemExit("서버 검증 실패. supabase-verification.json 을 보세요. complete_storage.py 를 돌리지 않는다.")
    write_json(root / "verified-model-runs.json", [{"model_run_id": r, "storage_verified_at": now} for r in runs])
    print("서버 검증 통과 → python complete_storage.py")


if __name__ == "__main__":
    main()
