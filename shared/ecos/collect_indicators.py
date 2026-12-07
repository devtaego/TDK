"""ECOS multi-series backfill: five-year local archive, one-year service batch."""
import argparse
import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

import duckdb

from ecos_client import configured_api_key, fetch_pages, make_session
from air_paths import duckdb_path

HERE = Path(__file__).resolve().parent
RULE = "ecos-observations-v1"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def period_bounds(value, cycle):
    patterns = {"D": r"\d{8}", "M": r"\d{6}", "Q": r"\d{4}Q[1-4]"}
    if cycle not in patterns or not re.fullmatch(patterns[cycle], value):
        raise ValueError("Invalid ECOS reference period.")
    year = int(value[:4])
    if cycle == "D":
        start = end = datetime.strptime(value, "%Y%m%d").date()
    elif cycle == "M":
        month = int(value[4:])
        start = date(year, month, 1)
        end = date(year, month, calendar.monthrange(year, month)[1])
    else:
        month = int(value[-1]) * 3
        start = date(year, month - 2, 1)
        end = date(year, month, calendar.monthrange(year, month)[1])
    return start, end


def period_key(day, cycle):
    return day.strftime("%Y%m%d" if cycle == "D" else "%Y%m") if cycle != "Q" else f"{day.year}Q{(day.month - 1)//3 + 1}"


def periods(start, end, cycle):
    """Include completed periods whose end falls inside the requested date range."""
    day, result = start, []
    while day <= end:
        key = period_key(day, cycle)
        _, last = period_bounds(key, cycle)
        if start <= last <= end:
            result.append(key)
        day = last + timedelta(days=1)
    return result


def metadata_contract(definition, rows):
    selected = []
    groups = {r["GRP_CODE"] for r in rows if r["CYCLE"] == definition["cycle"]}
    if groups != {f"Group{i}" for i in range(1, len(definition["items"]) + 1)}:
        raise ValueError("ECOS dimension count changed.")
    for i, (code, name) in enumerate(zip(definition["items"], definition["item_names"]), 1):
        matches = [r for r in rows if r["STAT_CODE"] == definition["table_code"] and r["CYCLE"] == definition["cycle"] and r["GRP_CODE"] == f"Group{i}" and r["ITEM_CODE"] == code]
        if len(matches) != 1 or matches[0]["ITEM_NAME"].strip() != name:
            raise ValueError("ECOS item identity changed.")
        selected.append(matches[0])
    units = {r["UNIT_NAME"] for r in selected if r.get("UNIT_NAME")}
    if units != {definition["unit"]}:
        raise ValueError("ECOS unit changed; revise the series definition explicitly.")
    return selected


def normalize(definition, rows, expected):
    seen, normalized = set(), []
    for raw in rows:
        if raw.get("STAT_CODE") != definition["table_code"] or raw.get("UNIT_NAME") != definition["unit"]:
            raise ValueError("ECOS table or unit mismatch.")
        for i in range(1, 5):
            expected_item = definition["items"][i-1] if i <= len(definition["items"]) else None
            if (raw.get(f"ITEM_CODE{i}") or None) != expected_item:
                raise ValueError("ECOS response has an unexpected item dimension.")
        key = raw["TIME"]
        first, last = period_bounds(key, definition["cycle"])
        if key not in expected or key in seen:
            raise ValueError("ECOS duplicate or out-of-range reference period.")
        try:
            value = Decimal(str(raw["DATA_VALUE"]))
            if not value.is_finite() or value != value.quantize(Decimal("0.000000000001")) or abs(value) >= Decimal("1e26"):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError("ECOS missing or invalid numeric observation.") from None
        # Negative growth/balances and zero are valid. Index/level constraints are series-specific.
        if definition["price_basis"] == "index" and value <= 0:
            raise ValueError("ECOS index must be positive.")
        if definition["metric_code"] == "BOK_BASE_RATE" and value < 0:
            raise ValueError("Invalid policy rate.")
        content = {"series_id": definition["series_id"], "period_key": key, "value": str(value.normalize()), "unit": definition["unit"]}
        normalized.append({**content, "period_start": str(first), "period_end": str(last), "content_hash": digest(content), "raw": raw})
        seen.add(key)
    if seen != set(expected):
        raise ValueError(f"ECOS internal coverage gap: {len(set(expected)-seen)} periods.")
    return sorted(normalized, key=lambda r: r["period_key"])


def trim_unreleased(definition, rows, expected):
    """GNI may have explicit trailing NULL placeholders before its later release."""
    if definition.get("missing_policy") != "trailing_null_unreleased":
        return rows, expected, []
    # Do not remove an unexpected/duplicate row by trimming it.
    if len(rows) != len(expected) or {r.get("TIME") for r in rows} != set(expected):
        raise ValueError("Unexpected ECOS periods before missing-value handling.")
    by_period = {r["TIME"]: r for r in rows}
    missing = [p for p in expected if by_period[p].get("DATA_VALUE") is None]
    if missing and (missing != expected[-len(missing):] or len(missing) == len(expected)):
        raise ValueError("ECOS internal NULL or entirely unavailable series.")
    return [r for r in rows if r["TIME"] not in missing], [p for p in expected if p not in missing], missing


def open_store(path):
    con = duckdb.connect(str(path))
    con.execute("""CREATE TABLE IF NOT EXISTS indicator_series(
        series_id VARCHAR PRIMARY KEY, definition_json VARCHAR NOT NULL, definition_hash VARCHAR NOT NULL);
      CREATE TABLE IF NOT EXISTS indicator_runs(
        run_id VARCHAR PRIMARY KEY, started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ,
        status VARCHAR, start_date DATE, end_date DATE, service_start DATE, manifest_path VARCHAR);
      CREATE TABLE IF NOT EXISTS indicator_versions(
        series_id VARCHAR, period_key VARCHAR, content_hash VARCHAR,
        period_start DATE, period_end DATE, value DECIMAL(38,12), unit VARCHAR,
        first_observed_at TIMESTAMPTZ, last_observed_at TIMESTAMPTZ, raw_json VARCHAR,
        PRIMARY KEY(series_id,period_key,content_hash));
      CREATE TABLE IF NOT EXISTS indicator_current(
        series_id VARCHAR, period_key VARCHAR, content_hash VARCHAR, observed_at TIMESTAMPTZ,
        PRIMARY KEY(series_id,period_key));
      CREATE TABLE IF NOT EXISTS indicator_sightings(
        run_id VARCHAR, series_id VARCHAR, period_key VARCHAR, content_hash VARCHAR,
        observed_at TIMESTAMPTZ, PRIMARY KEY(run_id,series_id,period_key));
      CREATE TABLE IF NOT EXISTS indicator_errors(
        run_id VARCHAR, series_id VARCHAR, error_code VARCHAR, message VARCHAR);
      CREATE OR REPLACE VIEW indicator_observations AS
        SELECT v.*,c.observed_at FROM indicator_current c JOIN indicator_versions v
        USING(series_id,period_key,content_hash);
    """)
    return con


def recover_interrupted(con):
    """A writer holds DuckDB's process lock, so preceding running rows are abandoned."""
    abandoned = con.execute("SELECT run_id,manifest_path FROM indicator_runs WHERE status='running'").fetchall()
    stamp = datetime.now(timezone.utc).isoformat()
    for run_id, manifest_path in abandoned:
        con.execute("INSERT INTO indicator_errors VALUES (?,NULL,'INTERRUPTED','Previous collector stopped before finalization.')", [run_id])
        con.execute("UPDATE indicator_runs SET status='failed',finished_at=? WHERE run_id=?", [stamp,run_id])
        path = Path(manifest_path)
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"run_id":run_id}
        state.update(status="failed",finished_at=stamp,supabase_applied=False,
                     errors=[{"code":"INTERRUPTED","message":"Previous collector stopped before finalization."}])
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(state,indent=2)+"\n",encoding="utf-8")
    return len(abandoned)


def save_series(con, definition, observations, run_id, observed):
    new = duplicates = changed = 0
    con.execute("BEGIN TRANSACTION")
    try:
        old_definition = con.execute("SELECT definition_json FROM indicator_series WHERE series_id=?", [definition["series_id"]]).fetchone()
        prior_definition = json.loads(old_definition[0]) if old_definition else None
        # A new validation policy does not change a series' statistical identity.
        identity = {k: v for k, v in definition.items() if k != "missing_policy"}
        if prior_definition and {k:v for k,v in prior_definition.items() if k != "missing_policy"} != identity:
            raise ValueError("Existing series definition changed; use a new series_id.")
        con.execute("INSERT INTO indicator_series VALUES (?,?,?) ON CONFLICT(series_id) DO UPDATE SET definition_json=excluded.definition_json,definition_hash=excluded.definition_hash", [definition["series_id"], canonical(definition), digest(definition)])
        for row in observations:
            identity = [row["series_id"], row["period_key"], row["content_hash"]]
            current = con.execute("SELECT content_hash FROM indicator_current WHERE series_id=? AND period_key=?", identity[:2]).fetchone()
            if current is None:
                new += 1
            elif current[0] == row["content_hash"]:
                duplicates += 1
            else:
                changed += 1
            con.execute("""INSERT INTO indicator_versions VALUES (?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(series_id,period_key,content_hash) DO UPDATE SET last_observed_at=excluded.last_observed_at""",
                [*identity, row["period_start"], row["period_end"], row["value"], row["unit"], observed, observed, canonical(row["raw"])])
            con.execute("""INSERT INTO indicator_current VALUES (?,?,?,?) ON CONFLICT(series_id,period_key)
                DO UPDATE SET content_hash=excluded.content_hash,observed_at=excluded.observed_at""", [*identity, observed])
            con.execute("INSERT INTO indicator_sightings VALUES (?,?,?,?,?)", [run_id, *identity, observed])
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return {"new": new, "duplicates": duplicates, "revised": changed}


def sql_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def service_sql(batch):
    # The server repeats the one-year bound check, independently of the export filter.
    return "SELECT air.sync_ecos_observations(" + sql_literal(canonical(batch)) + "::jsonb);\n"


def collect(args):
    if not args.start <= args.service_start <= args.end:
        raise ValueError("Invalid collection/service date bounds.")
    definitions = json.loads(args.registry.read_text(encoding="utf-8"))["definitions"]
    if args.series:
        requested = set(args.series)
        definitions = [d for d in definitions if d["series_id"] in requested]
        if {d["series_id"] for d in definitions} != requested:
            raise ValueError("Unknown requested series.")
    args.output.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    run_path = args.output / "runs" / run_id
    run_path.mkdir(parents=True)
    started = datetime.now(timezone.utc).isoformat()
    manifest = {"run_id": run_id, "rule_version": RULE, "started_at": started,
                "requested_start": str(args.start), "requested_end": str(args.end),
                "service_start": str(args.service_start), "period_selection": "completed_period_end_within_window",
                "series": [], "errors": [], "supabase_applied": False,
                "release_event_creation": False, "vintage": "latest_snapshot_at_collection"}
    key = configured_api_key(HERE / ".env")
    metadata_cache, exported, exported_definitions = {}, [], []
    with open_store(duckdb_path("ecos.duckdb")) as con, make_session() as session:
        recover_interrupted(con)
        con.execute("INSERT INTO indicator_runs VALUES (?,?,NULL,'running',?,?,?,?)",
                    [run_id, started, args.start, args.end, args.service_start, str(run_path / "manifest.json")])
        (run_path / "manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        for definition in definitions:
            sid = definition["series_id"]
            try:
                table, cycle = definition["table_code"], definition["cycle"]
                if table not in metadata_cache:
                    metadata, pages = fetch_pages(session, key, "StatisticItemList", [table])
                    metadata_cache[table] = metadata
                    for i, page in enumerate(pages, 1):
                        (run_path / f"metadata-{table}-{i:03}.json").write_bytes(page)
                contract = metadata_contract(definition, metadata_cache[table])
                requested_periods = periods(args.start, args.end, cycle)
                available_start = max(r["START_TIME"] for r in contract)
                available_end = min(r["END_TIME"] for r in contract)
                expected = [p for p in requested_periods if available_start <= p <= available_end]
                if not expected:
                    raise ValueError("ECOS has no data in the requested range.")
                rows, pages = fetch_pages(session, key, "StatisticSearch", [table, cycle, expected[0], expected[-1], *definition["items"]])
                observed = datetime.now(timezone.utc).isoformat()
                # Save successful API responses even if semantic validation rejects them.
                for i, page in enumerate(pages, 1):
                    (run_path / f"{sid}-page-{i:03}.json").write_bytes(page)
                rows, expected, null_periods = trim_unreleased(definition, rows, expected)
                normalized = normalize(definition, rows, expected)
                if sid == "BOK_BASE_RATE":
                    from air_ecos_collect import expected_data, validate
                    reference = json.loads((HERE / "bok-reference.json").read_text(encoding="utf-8"))
                    lower, upper = period_bounds(expected[0], "D")[0], period_bounds(expected[-1], "D")[1]
                    if not date.fromisoformat(reference["start"]) <= lower <= upper <= date.fromisoformat(reference["end"]):
                        raise ValueError("Policy rate range exceeds official reference snapshot.")
                    reference_values, _ = expected_data(reference, lower, upper)
                    validate({date.fromisoformat(r["period_start"]): Decimal(r["value"]) for r in normalized}, reference_values, lower, upper)
                counts = save_series(con, definition, normalized, run_id, observed)
                selected = [r for r in normalized if args.service_start <= date.fromisoformat(r["period_end"]) <= args.end]
                exported.extend({**r, "observed_at": observed} for r in selected)
                exported_definitions.append(definition)
                manifest["series"].append({"series_id": sid, "cycle": cycle, "unit": definition["unit"],
                    "rows": len(normalized), **counts, "actual_start": expected[0], "actual_end": expected[-1],
                    "unavailable_periods": sorted(set(requested_periods) - set(expected)),
                    "explicit_null_periods": null_periods,
                    "coverage_complete": expected == requested_periods, "internal_gaps": 0,
                    "service_rows": len(selected), "raw_pages": len(pages), "observed_at": observed})
                print(f"{sid}: rows={len(normalized)}, new={counts['new']}, duplicate={counts['duplicates']}, revised={counts['revised']}", flush=True)
            except (RuntimeError, ValueError, KeyError, TypeError) as error:
                # Only locally generated messages are safe. Do not echo arbitrary row/error values.
                code = "ECOS_SERIES_FAILED"
                message = "Transport, metadata, numeric, reference or coverage validation failed. Inspect saved sanitized responses."
                con.execute("INSERT INTO indicator_errors VALUES (?,?,?,?)", [run_id, sid, code, message])
                manifest["errors"].append({"series_id": sid, "code": code, "message": message})
                print(f"{sid}: FAILED ({type(error).__name__})", flush=True)
        status = "succeeded" if not manifest["errors"] else "partially_succeeded" if manifest["series"] else "failed"
        finished = datetime.now(timezone.utc).isoformat()
        manifest.update(status=status, finished_at=finished, observations=sum(r["rows"] for r in manifest["series"]), service_observations=len(exported))
        batch = {"run_id": run_id, "rule_version": RULE, "start": str(args.service_start), "end": str(args.end),
                 "started_at": started, "finished_at": finished, "status": status,
                 "series": exported_definitions, "observations": exported, "errors": manifest["errors"]}
        batch_path = run_path / "service-batch.json"
        batch_path.write_text(canonical(batch) + "\n", encoding="utf-8")
        (run_path / "service.sql").write_text(service_sql(batch), encoding="utf-8")
        manifest["batch_sha256"] = digest(batch)
        manifest["series_count"] = len(manifest["series"])
        manifest["raw_files"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(run_path.glob("*-*.json")) if p != batch_path}
        parquet = run_path / "observations.parquet"
        con.execute("""COPY (SELECT v.*,s.run_id,s.observed_at AS collected_at FROM indicator_sightings s
            JOIN indicator_versions v USING(series_id,period_key,content_hash) WHERE run_id=?)
            TO ? (FORMAT PARQUET, COMPRESSION ZSTD)""", [run_id, str(parquet)])
        if con.execute("SELECT count(*) FROM read_parquet(?)", [str(parquet)]).fetchone()[0] != manifest["observations"]:
            raise RuntimeError("Parquet read-back mismatch.")
        con.execute("UPDATE indicator_runs SET status=?,finished_at=? WHERE run_id=?", [status, finished, run_id])
        (run_path / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(run_path)
    return 0 if not manifest["errors"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=HERE / "series-registry.json")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2021, 12, 5))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 4))
    parser.add_argument("--service-start", type=date.fromisoformat, default=date(2025, 12, 5))
    parser.add_argument("--series", nargs="+")
    parser.add_argument("--output", type=Path, default=HERE / "data",
                        help="실행 산출물(runs/) 위치. DuckDB 위치는 AIR_DUCKDB_ROOT 가 정한다")
    return collect(parser.parse_args())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError):
        raise SystemExit("ECOS collection failed. No credential or authenticated URL logged.") from None
