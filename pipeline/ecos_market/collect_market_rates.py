"""ECOS 일별 시장 지표 수집: 원/달러 종가(15:30)·국고채 3년·10년.

data_analysis 의 ECOS 수집기(shared/ecos/collect_indicators.py, 57ac8e5 에서 이 폴더로 복사)를 그대로 쓰고,
일별 '시장이 열린 날' 계열에 맞는 검증만 더한다. 원래 수집기는 일별(D) 계열에 달력의 모든 날을 기대해서
(기준금리처럼) 영업일에만 값이 있는 환율·금리는 '빈 날' 로 실패한다.

검증 (missing_policy = market_days)
  - 값은 평일에만 있다 (주말 값이 있으면 실패)
  - 거래일(app/data/krx_holidays.json)에 값이 빠지면 실패. 단 마지막 거래일 하루는 공표 지연으로 허용
  - 거래소 휴장일에 값이 있으면 허용하고 기록한다 (예: 외환시장은 근로자의날에도 열린 해가 있다)
  - 값 범위·하루 변화 한도 (registry 의 sanity) — 단위·자릿수 오류를 잡는다
  - ECOS 메타데이터의 항목 이름·단위가 정의와 같아야 한다 (원래 수집기의 metadata_contract)

저장 (원래 수집기와 같다)
  <output>/runs/<run_id>/  원본 응답 JSON, observations.parquet, manifest.json, service-batch.json, service.sql
  <AIR_DUCKDB_ROOT>/ecos_market.duckdb  (indicator_* 표. 39계열 ecos.duckdb 와 섞지 않는다)
  service.sql 은 air.sync_ecos_observations(규칙 ecos-observations-v1, 최근 1년) 를 부른다
  → 운영 적용 전 air.event_types 에 MARKET_DATA.* 가 있어야 한다 (db/24_market_data_types.sql)

사용 (PowerShell): README.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # 복사한 data_analysis 모듈 (ecos_client, collect_indicators, air_paths)

from air_paths import duckdb_path  # noqa: E402
from collect_indicators import (RULE, canonical, digest, metadata_contract, open_store,  # noqa: E402
                                recover_interrupted, save_series, service_sql)

REPO = HERE.parent.parent
DEFAULT_HOLIDAYS = REPO / "app" / "data" / "krx_holidays.json"
KST = ZoneInfo("Asia/Seoul")
# ECOS 키: data_analysis ECOS 수집기가 쓰는 .env 를 그대로 쓴다 (dev-handoff\shared\ecos\.env 의 ECOS_API_KEY).
# 다른 곳이면 AIR_ECOS_ENV 환경변수나 --env 로 바꾼다
DEFAULT_ENV = Path(os.environ.get("AIR_ECOS_ENV") or
                   Path.home() / "Documents" / "ChatGPT" / "2차 프로젝트(air)" / "dev-handoff" / "shared" / "ecos" / ".env")


# ---------- 거래일 ----------
class TradingDays:
    """krx_holidays.json (확정 + 추정) 으로 평일 중 휴장일을 뺀다. 달력이 덮지 못하는 날이면 멈춘다."""

    def __init__(self, path: Path):
        p = json.loads(Path(path).read_text(encoding="utf-8"))
        self.closed = {date.fromisoformat(d) for d in p["holidays"] + p.get("provisional", [])}
        self.start = date.fromisoformat(p["holidays_from"])
        self.end = date.fromisoformat(p.get("provisional_through") or p["covered_through"])
        self.names = p.get("names", {})

    def between(self, start: date, end: date) -> list[date]:
        if start < self.start or end > self.end:
            raise ValueError(f"휴장일 달력이 {start}~{end} 를 덮지 못합니다 ({self.start}~{self.end}). "
                             "pipeline/krx_holidays 를 다시 돌리세요.")
        out, d = [], start
        while d <= end:
            if d.weekday() < 5 and d not in self.closed:
                out.append(d)
            d += timedelta(days=1)
        return out


def one_year_window(end: date) -> date:
    """air.sync_ecos_observations 의 서비스 창: lo = (hi - interval '1 year') + 1일."""
    try:
        lo = end.replace(year=end.year - 1)
    except ValueError:  # 2/29
        lo = end.replace(year=end.year - 1, day=28)
    return lo + timedelta(days=1)


# ---------- 검증 ----------
def normalize_market(definition: dict, rows: list[dict], start: date, end: date, cal: TradingDays,
                     sanity: dict | None = None) -> tuple[list[dict], dict]:
    """ECOS 행 → 원래 수집기와 같은 모양의 관측 목록 + 검증 보고."""
    sid = definition["series_id"]
    seen: dict[date, dict] = {}
    for raw in rows:
        if raw.get("STAT_CODE") != definition["table_code"] or raw.get("UNIT_NAME") != definition["unit"]:
            raise ValueError(f"{sid}: 통계표 또는 단위가 다릅니다")
        for i in range(1, 5):
            want = definition["items"][i - 1] if i <= len(definition["items"]) else None
            if (raw.get(f"ITEM_CODE{i}") or None) != want:
                raise ValueError(f"{sid}: 항목 코드가 다릅니다")
        key = raw.get("TIME", "")
        try:
            d = datetime.strptime(key, "%Y%m%d").date()
        except ValueError:
            raise ValueError(f"{sid}: 일별 시점 형식이 아닙니다") from None
        if not start <= d <= end or d in seen:
            raise ValueError(f"{sid}: 범위 밖이거나 중복된 날짜 {d}")
        if d.weekday() >= 5:
            raise ValueError(f"{sid}: 주말 값 {d}")
        try:
            value = Decimal(str(raw["DATA_VALUE"]))
            if not value.is_finite():
                raise InvalidOperation
        except (InvalidOperation, KeyError, TypeError):
            raise ValueError(f"{sid}: 숫자가 아닌 값 {d}") from None
        seen[d] = {"raw": raw, "value": value}

    days = sorted(seen)
    trading = cal.between(start, end)
    missing = [d for d in trading if d not in seen]
    lag_allowed = [missing[-1]] if missing and missing[-1] == trading[-1] else []
    hard_missing = [d for d in missing if d not in lag_allowed]
    if hard_missing:
        raise ValueError(f"{sid}: 거래일 값 누락 {len(hard_missing)}일 (예: {[str(d) for d in hard_missing[:5]]})")
    on_holiday = [d for d in days if d not in set(trading)]

    s = sanity or {}
    jumps = []
    for prev, cur in zip(days, days[1:]):
        a, b = seen[prev]["value"], seen[cur]["value"]
        if "max_abs_change_pct" in s and a and abs(b / a - 1) * 100 > s["max_abs_change_pct"]:
            jumps.append(str(cur))
        if "max_abs_change" in s and abs(b - a) > Decimal(str(s["max_abs_change"])):
            jumps.append(str(cur))
    out_of_range = [str(d) for d in days if not s.get("min", -1e30) <= float(seen[d]["value"]) <= s.get("max", 1e30)]
    if jumps or out_of_range:
        raise ValueError(f"{sid}: 값 범위·하루 변화 한도 위반 (범위 밖 {out_of_range[:3]}, 급변 {jumps[:3]})")

    observations = []
    for d in days:
        value = seen[d]["value"]
        content = {"series_id": sid, "period_key": d.strftime("%Y%m%d"), "value": str(value.normalize()),
                   "unit": definition["unit"]}
        observations.append({**content, "period_start": str(d), "period_end": str(d),
                             "content_hash": digest(content), "raw": seen[d]["raw"]})
    report = {"rows": len(observations), "first": str(days[0]) if days else None, "last": str(days[-1]) if days else None,
              "trading_days": len(trading), "missing_last_day_allowed": [str(d) for d in lag_allowed],
              "values_on_krx_holidays": [f"{d} {cal.names.get(str(d), '')}".strip() for d in on_holiday]}
    if days:
        moves = [abs(float(seen[b]["value"]) - float(seen[a]["value"])) for a, b in zip(days, days[1:])]
        pct = [abs(float(seen[b]["value"]) / float(seen[a]["value"]) - 1) * 100 for a, b in zip(days, days[1:])
               if float(seen[a]["value"])]
        report["max_daily_abs_change"] = round(max(moves), 4) if moves else None
        report["max_daily_change_pct"] = round(max(pct), 3) if pct else None
    return observations, report


# ---------- 수집 ----------
def collect(args) -> int:
    from ecos_client import configured_api_key, fetch_pages, make_session

    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    definitions = registry["definitions"]
    if args.series:
        definitions = [d for d in definitions if d["series_id"] in set(args.series)]
        if {d["series_id"] for d in definitions} != set(args.series):
            raise ValueError("등록되지 않은 계열")
    cal = TradingDays(args.holidays)
    service_start = one_year_window(args.end)
    # 운영 적재(service.sql)는 최근 1년 창 전체를 받았을 때만 만든다 (sync 함수가 창 모양을 검사한다)
    make_service = args.start <= service_start

    key = "sample" if args.sample else configured_api_key(args.env)
    if not key:
        raise ValueError(f"ECOS_API_KEY 를 찾지 못했습니다: {args.env} (없으면 환경변수 ECOS_API_KEY)")
    page_size = 10 if args.sample else 500
    run_id = str(uuid.uuid4())
    run_path = args.output / "runs" / run_id
    run_path.mkdir(parents=True)
    started = datetime.now(timezone.utc).isoformat()
    manifest = {"run_id": run_id, "rule_version": RULE, "collector": "pipeline/ecos_market/collect_market_rates.py",
                "started_at": started, "requested_start": str(args.start), "requested_end": str(args.end),
                "service_start": str(service_start) if make_service else None, "validation": "market_days (krx_holidays.json)",
                "sample_key": bool(args.sample), "series": [], "errors": [], "supabase_applied": False,
                "release_event_creation": False, "vintage": "latest_snapshot_at_collection"}
    exported, exported_definitions, metadata_cache = [], [], {}
    db = duckdb_path(args.duckdb_name)
    with open_store(db) as con, make_session() as session:
        recover_interrupted(con)
        con.execute("INSERT INTO indicator_runs VALUES (?,?,NULL,'running',?,?,?,?)",
                    [run_id, started, args.start, args.end, service_start, str(run_path / "manifest.json")])
        for definition in definitions:
            sid, table = definition["series_id"], definition["table_code"]
            try:
                if table not in metadata_cache:
                    meta, pages = fetch_pages(session, key, "StatisticItemList", [table], page_size=page_size)
                    metadata_cache[table] = meta
                    for i, page in enumerate(pages, 1):
                        (run_path / f"metadata-{table}-{i:03}.json").write_bytes(page)
                metadata_contract(definition, metadata_cache[table])
                rows, pages = fetch_pages(session, key, "StatisticSearch",
                                          [table, "D", args.start.strftime("%Y%m%d"), args.end.strftime("%Y%m%d"),
                                           *definition["items"]], page_size=page_size)
                observed = datetime.now(timezone.utc).isoformat()
                for i, page in enumerate(pages, 1):
                    (run_path / f"{sid}-page-{i:03}.json").write_bytes(page)
                normalized, report = normalize_market(definition, rows, args.start, args.end, cal,
                                                      registry.get("sanity", {}).get(sid))
                counts = save_series(con, definition, normalized, run_id, observed)
                selected = [r for r in normalized if service_start <= date.fromisoformat(r["period_end"]) <= args.end]
                exported.extend({**r, "observed_at": observed} for r in selected)
                exported_definitions.append(definition)
                manifest["series"].append({"series_id": sid, "cycle": "D", "unit": definition["unit"], **report,
                                           **counts, "service_rows": len(selected), "raw_pages": len(pages),
                                           "observed_at": observed})
                print(f"{sid}: rows={report['rows']} {report['first']}~{report['last']} new={counts['new']} "
                      f"revised={counts['revised']} holiday_values={len(report['values_on_krx_holidays'])}", flush=True)
            except (RuntimeError, ValueError, KeyError, TypeError) as error:
                # 원래 수집기처럼 키·URL 이 섞일 수 있는 예외 원문은 남기지 않는다. 우리 쪽 검증 메시지만 남긴다.
                # ecos_client 의 RuntimeError 문구는 키·URL 을 담지 않도록 고정돼 있다
                msg = str(error) if (isinstance(error, ValueError) and str(error).startswith(sid)) \
                    or isinstance(error, RuntimeError) else "메타데이터 항목·단위가 정의와 다르거나 응답 형식이 다릅니다."
                con.execute("INSERT INTO indicator_errors VALUES (?,?,?,?)", [run_id, sid, "ECOS_SERIES_FAILED", msg])
                manifest["errors"].append({"series_id": sid, "code": "ECOS_SERIES_FAILED", "message": msg})
                print(f"{sid}: FAILED — {msg}", flush=True)
        status = "succeeded" if not manifest["errors"] else "partially_succeeded" if manifest["series"] else "failed"
        finished = datetime.now(timezone.utc).isoformat()
        manifest.update(status=status, finished_at=finished,
                        observations=sum(s["rows"] for s in manifest["series"]), service_observations=len(exported))
        batch = {"run_id": run_id, "rule_version": RULE, "start": str(service_start), "end": str(args.end),
                 "started_at": started, "finished_at": finished, "status": status,
                 "series": exported_definitions, "observations": exported, "errors": manifest["errors"]}
        if make_service and exported:
            (run_path / "service-batch.json").write_text(canonical(batch) + "\n", encoding="utf-8")
            (run_path / "service.sql").write_text(service_sql(batch), encoding="utf-8")
            manifest["batch_sha256"] = digest(batch)
        else:
            manifest["service_batch"] = "만들지 않음 (최근 1년 창을 다 받지 않은 시험 실행이거나 관측 0건)"
        manifest["raw_files"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sorted(run_path.glob("*-*.json"))}
        parquet = run_path / "observations.parquet"
        con.execute("""COPY (SELECT v.*, s.run_id, s.observed_at AS collected_at FROM indicator_sightings s
            JOIN indicator_versions v USING(series_id, period_key, content_hash) WHERE run_id=?)
            TO ? (FORMAT PARQUET, COMPRESSION ZSTD)""", [run_id, str(parquet)])
        if con.execute("SELECT count(*) FROM read_parquet(?)", [str(parquet)]).fetchone()[0] != manifest["observations"]:
            raise RuntimeError("parquet 다시 읽기 건수 불일치")
        con.execute("UPDATE indicator_runs SET status=?, finished_at=? WHERE run_id=?", [status, finished, run_id])
        (run_path / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(run_path)
    if args.publish:
        if not (make_service and exported):
            raise ValueError("올릴 서비스 배치가 없습니다 (최근 1년 창 전체를 받아야 한다)")
        receipt = publish(batch)
        manifest.update(supabase_applied=True, service_receipt=receipt)
        (run_path / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8")
        print("supabase:", json.dumps(receipt, ensure_ascii=False))
    return 0 if not manifest["errors"] else 1


# ---------- 운영 적재 ----------
MIGRATION_24 = "\n".join(line for line in (HERE / "24_market_data_types.sql").read_text(encoding="utf-8").splitlines()
                         if line.strip().lower() not in ("begin;", "commit;") and not line.startswith("--"))


def publish(batch: dict) -> dict:
    """마이그레이션 24 를 확인(없으면 넣음)하고 air.sync_ecos_observations 로 최근 1년을 올린다. 그 함수가 창 밖(1년보다 오래된) 이 계열 관측을 지운다
    → 매일 돌리면 새 날 하나가 들어가고 가장 오래된 날 하나가 빠진다. 같은 run 을 다시 올리면 already_applied.
    연결 문자열은 환경변수 AIR_ECOS_DATABASE_URL 로만 받고 출력하지 않는다."""
    url = os.environ.get("AIR_ECOS_DATABASE_URL", "").strip()
    if not url:
        raise ValueError("AIR_ECOS_DATABASE_URL 을 설정하세요 (값은 출력하지 않는다)")
    try:
        import psycopg
    except ImportError:
        raise ValueError('pip install "psycopg[binary]" 가 필요합니다') from None
    try:
        with psycopg.connect(url, connect_timeout=15) as conn, conn.cursor() as cur:
            # 마이그레이션 24 (사건 유형 2개, on conflict do nothing — 이미 있으면 아무것도 안 한다)
            cur.execute(MIGRATION_24)
            cur.execute("select air.sync_ecos_observations(%s::jsonb)", [canonical(batch)])
            receipt = cur.fetchone()[0]
    except psycopg.Error as e:
        # 서버 오류 문구(예: event_types 없음)는 남기되 연결 정보는 담지 않는다
        raise RuntimeError(f"운영 적재 실패: {type(e).__name__}: {getattr(e.diag, 'message_primary', None) or '연결 실패'}") from None
    if receipt["run_id"] != batch["run_id"] or receipt["observations"] != len(batch["observations"]) \
            or str(receipt["service_start"]) != batch["start"] or str(receipt["service_end"]) != batch["end"]:
        raise RuntimeError("운영 적재 영수증이 이번 실행과 맞지 않습니다")
    return receipt


def main(argv=None) -> int:
    today = datetime.now(KST).date()
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--registry", type=Path, default=HERE / "market-rates-registry.json")
    p.add_argument("--holidays", type=Path, default=DEFAULT_HOLIDAYS)
    p.add_argument("--start", type=date.fromisoformat, default=None,
                   help="기본 2021-12-06 (다른 ECOS 계열·DART 목록과 같은 5년). --daily 면 최근 1년 창 시작일")
    p.add_argument("--daily", action="store_true",
                   help="매일 갱신: 최근 1년(서비스 창)만 받는다. 계열마다 요청 1~2번")
    p.add_argument("--publish", action="store_true",
                   help="받은 뒤 운영 Supabase 에 최근 1년을 올린다 (AIR_ECOS_DATABASE_URL). 1년보다 오래된 날은 지워진다")
    p.add_argument("--end", type=date.fromisoformat, default=today - timedelta(days=1),
                   help="기본 어제 (오늘 종가는 아직 없다)")
    p.add_argument("--series", nargs="+")
    p.add_argument("--output", type=Path, required=True,
                   help="analysis-data\\parquet\\ecos\\market-rates (runs\\<run_id> 가 생긴다)")
    p.add_argument("--duckdb-name", default="ecos_market.duckdb")
    p.add_argument("--env", type=Path, default=DEFAULT_ENV,
                   help="ECOS_API_KEY 가 있는 .env. 기본 dev-handoff\\shared\\ecos\\.env (AIR_ECOS_ENV 로 바꿀 수 있다)")
    p.add_argument("--sample", action="store_true", help="ECOS 견본 키(한 번에 10행). 짧은 기간 시험용")
    args = p.parse_args(argv)
    if args.daily and args.start:
        p.error("--daily 와 --start 는 같이 쓰지 않는다")
    args.start = one_year_window(args.end) if args.daily else (args.start or date(2021, 12, 6))
    return collect(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError) as e:
        raise SystemExit(f"ECOS 시장 지표 수집 실패: {e}") from None
