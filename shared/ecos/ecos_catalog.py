"""Capture official ECOS catalogue without logging authenticated URLs."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

from ecos_client import configured_api_key, fetch_pages, make_session

HERE = Path(__file__).resolve().parent


def capture(output, operation, parameters):
    key = configured_api_key(HERE / ".env")
    with make_session() as session:
        rows, pages = fetch_pages(session, key, operation, parameters)
    output.mkdir(parents=True, exist_ok=True)
    label = "tables" if operation == "StatisticTableList" else f"items-{parameters[0]}"
    (output / f"{label}.json").write_text(json.dumps({
        "operation": operation, "parameters": parameters,
        "observed_at": datetime.now(timezone.utc).isoformat(), "rows": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for index, payload in enumerate(pages, 1):
        (output / f"{label}-page-{index:03}.json").write_bytes(payload)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--table", nargs="+")
    parser.add_argument("--pattern", default="기준금리|소비자물가|생산자물가|고용|경제활동|국민소득|국내총생산|소매|산업생산|수출입|국제수지|주택|재고")
    parser.add_argument("--output", type=Path, default=HERE / "data" / "catalog")
    args = parser.parse_args()
    rows = []
    for table in args.table or [None]:
        rows.extend(capture(args.output, "StatisticItemList" if table else "StatisticTableList", [table] if table else []))
    selected = [row for row in rows if re.search(args.pattern, json.dumps(row, ensure_ascii=False))]
    print(json.dumps(selected, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (RuntimeError, ValueError):
        raise SystemExit("ECOS catalogue capture failed; no credentials or request URL logged.") from None
