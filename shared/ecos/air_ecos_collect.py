import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import getpass
import hashlib
import json
import sys
from pathlib import Path
import tempfile
import warnings

import duckdb
from ecos_client import configured_api_key, fetch_pages, make_session

TABLE = "722Y001"
ITEM = "0101000"
API = "https://ecos.bok.or.kr/api/StatisticSearch"
PAGE_SIZE = 500


def daily_dates(start, end):
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def expected_data(reference, start, end):
    changes = sorted((date.fromisoformat(row["date"]), Decimal(row["rate"]))
                     for row in reference["changes"])
    expected = {}
    index = 0
    for day in daily_dates(start - timedelta(days=1), end):
        while index < len(changes) and changes[index][0] <= day:
            index += 1
        if index == 0:
            raise ValueError("Official reference has no opening rate.")
        expected[day] = changes[index - 1][1]
    meetings = []
    for item in reference["calendar"]:
        day = date.fromisoformat(item["date"])
        if start <= day <= end:
            previous = expected[day - timedelta(days=1)]
            actual = expected[day]
            meetings.append((day, previous, actual, actual - previous,
                             item["url"], reference["rate_history_url"]))
    dates = {row[0] for row in meetings}
    if len(dates) != len(meetings):
        raise ValueError("Official reference contains duplicate meetings.")
    if any(start <= day <= end and day not in dates for day, _ in changes):
        raise ValueError("Official rate change has no matching meeting in the reference.")
    return expected, meetings


def fetch_ecos(session, key, start, end):
    batch, pages = fetch_pages(session, key, "StatisticSearch", [
        TABLE, "D", start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), ITEM,
    ])
    rows = {}
    for row in batch:
        try:
            if row["STAT_CODE"] != TABLE or row["ITEM_CODE1"] != ITEM:
                raise ValueError
            day = datetime.strptime(row["TIME"], "%Y%m%d").date()
            value = Decimal(str(row["DATA_VALUE"]))
            if not value.is_finite() or value != value.quantize(Decimal("0.000001")):
                raise ValueError
        except (ValueError, TypeError, KeyError, InvalidOperation):
            raise RuntimeError("ECOS returned an invalid rate row.") from None
        if day in rows or not start <= day <= end:
            raise RuntimeError("ECOS returned a duplicate or out-of-range date.")
        rows[day] = value
    return rows, pages


def validate(actual, expected, start, end):
    required = {day: expected[day] for day in daily_dates(start, end)}
    missing = sorted(required.keys() - actual.keys())
    extra = sorted(actual.keys() - required.keys())
    mismatch = [day for day in sorted(required.keys() & actual.keys()) if required[day] != actual[day]]
    if missing == [end] and actual and not extra and not mismatch:
        return end - timedelta(days=1)
    if missing or extra or mismatch:
        raise RuntimeError(
            f"Rate validation failed: missing={len(missing)}, extra={len(extra)}, "
            f"mismatch={len(mismatch)}; first affected dates={(missing + extra + mismatch)[:5]}."
        )
    return end


def publish(output, start, end, rates, meetings, reference_bytes, pages, *, requested_end=None):
    requested_end = end if requested_end is None else requested_end
    variant = "ecos-verified" if pages else "bok-reference"
    digest = hashlib.sha256(f"{start}:{requested_end}".encode())
    for payload in [reference_bytes, *pages]:
        digest.update(hashlib.sha256(payload).digest())
    destination = output / f"{variant}_{start}_{end}_{digest.hexdigest()[:16]}"
    output.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            stage = Path(tmp) / "bundle"
            stage.mkdir()
            with duckdb.connect() as con:
                con.execute("CREATE TABLE daily(rate_date DATE PRIMARY KEY, rate_pct DECIMAL(12,6), source VARCHAR)")
                con.executemany("INSERT INTO daily VALUES (?, ?, ?)",
                                [(day, rate, variant) for day, rate in sorted(rates.items())])
                con.execute("""CREATE TABLE decisions(decision_date DATE PRIMARY KEY,
                    previous_rate_pct DECIMAL(12,6), actual_rate_pct DECIMAL(12,6),
                    change_pp DECIMAL(12,6), calendar_url VARCHAR, rate_history_url VARCHAR)""")
                if meetings:
                    con.executemany("INSERT INTO decisions VALUES (?, ?, ?, ?, ?, ?)", meetings)
                for table, path in [("daily", stage / "daily_rates.parquet"),
                                    ("decisions", stage / "decisions.parquet")]:
                    con.execute(f"COPY {table} TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(path)])
                    if con.execute("SELECT COUNT(*) FROM read_parquet(?)", [str(path)]).fetchone() != con.execute(f"SELECT COUNT(*) FROM {table}").fetchone():
                        raise RuntimeError("Parquet read-back count mismatch.")
            for index, page in enumerate(pages, start=1):
                (stage / f"ecos-page-{index:03}.json").write_bytes(page)
            (stage / "manifest.json").write_text(json.dumps({
                "mode": variant, "start": str(start), "end": str(end),
                "requested_end": str(requested_end), "coverage_complete": end == requested_end,
                "missing_dates": [str(requested_end)] if end != requested_end else [],
                "daily_rows": len(rates), "decision_rows": len(meetings),
                "raw_pages": len(pages), "ecos_verified": bool(pages),
                "reference_sha256": hashlib.sha256(reference_bytes).hexdigest(),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }, indent=2) + "\n", encoding="utf-8")
            stage.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description="ECOS policy-rate backfill and official BOK validation.")
    parser.add_argument("--reference", type=Path, default=Path(__file__).with_name("bok-reference.json"))
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, default=Path("data"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reference-only", action="store_true")
    mode.add_argument("--prompt-key", action="store_true", help="Read the ECOS API key without echoing or saving it.")
    args = parser.parse_args()
    reference_bytes = args.reference.read_bytes()
    reference = json.loads(reference_bytes)
    lower, upper = (date.fromisoformat(reference[key]) for key in ("start", "end"))
    start, end = args.start or lower, args.end or upper
    if not lower <= start <= end <= upper:
        raise ValueError("Requested range exceeds the official reference snapshot.")
    expected, meetings = expected_data(reference, start, end)
    requested_end = end
    if args.reference_only:
        rows = {day: expected[day] for day in daily_dates(start, end)}
        pages = []
    else:
        if args.prompt_key:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                try:
                    key = getpass.getpass("ECOS Open API key: ").strip()
                except (EOFError, getpass.GetPassWarning):
                    raise RuntimeError("Open an interactive terminal to enter the key securely.") from None
        else:
            key = configured_api_key(Path(__file__).with_name(".env"))
        if not key:
            raise RuntimeError("Set ECOS_API_KEY in the local .env or process environment before fetching.")
        with make_session() as session:
            rows, pages = fetch_ecos(session, key, start, end)
        end = validate(rows, expected, start, requested_end)
        if end != requested_end:
            meetings = [meeting for meeting in meetings if meeting[0] <= end]
            print(f"ECOS omitted {requested_end}; saving verified data through {end}.", file=sys.stderr)
    print(publish(args.output, start, end, rows, meetings, reference_bytes, pages, requested_end=requested_end))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
