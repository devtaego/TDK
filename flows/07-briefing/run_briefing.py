"""브리핑 한 건을 만든다.

    # DB 없이 (가상 값)
    python run_briefing.py --demo --slot midday --at 2026-12-08T12:30
    # 실제 DB, 컨텍스트만 보기 (LLM 호출 없음)
    python run_briefing.py --user-id <uuid> --slot morning --print-context
    # 실제 DB, 생성 + 저장 (air.briefing_runs)
    python run_briefing.py --user-id <uuid> --slot close --save

--at 을 주지 않으면 지금 시각이 마감시각이다. --at 은 KST 로 읽는다.
ANTHROPIC_API_KEY 가 없으면 LLM 없이 템플릿 브리핑을 만든다 (status=fallback).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from air_briefing.context import build_context, context_hash, to_json  # noqa: E402
from air_briefing.llm import embedder_from_env, writer_from_env  # noqa: E402
from air_briefing.pipeline import generate  # noqa: E402
from air_briefing.prompt import build_messages  # noqa: E402
from air_briefing.render import push_text, render_text  # noqa: E402
from air_briefing.slots import KST, SLOTS  # noqa: E402

HERE = Path(__file__).resolve().parent


def parse_at(text: str | None) -> datetime:
    if not text:
        return datetime.now(KST)
    ts = datetime.fromisoformat(text)
    return ts.replace(tzinfo=KST) if ts.tzinfo is None else ts.astimezone(KST)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="정기 브리핑 생성 (흐름 7)")
    ap.add_argument("--slot", required=True, choices=SLOTS)
    ap.add_argument("--user-id", help="auth.users 의 uuid. --demo 면 생략")
    ap.add_argument("--at", help="마감시각 (KST, 예: 2026-12-08T07:30)")
    ap.add_argument("--config", default=str(HERE / "config.json"))
    ap.add_argument("--demo", action="store_true", help="DB 대신 가상 저장소")
    ap.add_argument("--print-context", action="store_true", help="컨텍스트 JSON 만 출력")
    ap.add_argument("--print-prompt", action="store_true", help="LLM 에 보낼 system/user 를 출력")
    ap.add_argument("--no-llm", action="store_true", help="키가 있어도 템플릿으로")
    ap.add_argument("--save", action="store_true", help="air.briefing_runs 에 저장")
    args = ap.parse_args(argv)

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cutoff = parse_at(args.at)

    conn = None
    if args.demo:
        from air_briefing.demo import DemoRepository
        repo, user_id = DemoRepository(cutoff.date()), args.user_id or "demo-user"
        embedder = None
    else:
        if not args.user_id:
            ap.error("--user-id 가 필요하다 (--demo 가 아니면)")
        from air_briefing.repository import SupabaseRepository, connect
        conn = connect()
        repo, user_id = SupabaseRepository(conn), args.user_id
        embedder = embedder_from_env()

    try:
        ctx = build_context(repo, user_id, args.slot, cutoff, cfg, embedder)
        if args.print_context:
            print(to_json(ctx))
            return 0
        if args.print_prompt:
            system, user = build_messages(ctx)
            print(system, "\n\n----- user -----\n", user)
            return 0

        writer = None if args.no_llm else writer_from_env()
        result = generate(ctx, writer)
        text = render_text(result["output"], ctx)
        print(text)
        print(f"\n[status={result['status']} model={result['model']} "
              f"errors={len(result['verification']['final']['errors'])} "
              f"warnings={len(result['verification']['final']['warnings'])}]", file=sys.stderr)
        for e in result["verification"]["final"]["errors"] + result["verification"]["final"]["warnings"]:
            print("  " + e, file=sys.stderr)

        if args.save:
            if args.demo:
                ap.error("--demo 결과는 저장하지 않는다")
            briefing_id = repo.save_run({
                "user_id": user_id, "slot": args.slot, "briefing_date": ctx["briefing"]["cutoff_at"].date(),
                "cutoff_at": ctx["briefing"]["cutoff_at"], "context": ctx, "context_hash": context_hash(ctx),
                "prompt_version": cfg["prompt_version"], "model": result["model"],
                "output": {**result["output"], "push": push_text(result["output"])},
                "output_text": text, "verification": result["verification"], "status": result["status"],
            })
            print(f"saved briefing_id={briefing_id}", file=sys.stderr)
        return 0
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
