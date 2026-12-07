"""시세·수급 CSV 를 air.market_quotes / air.market_flows 에 넣는다.

브리핑은 Supabase 만 읽는다. 시세를 어디서 받든(키움 REST, 해외 시세 API, 수동 입력)
이 CSV 모양으로 맞춰 넣으면 된다. 슬롯 10분 전에 돌린다 (07:20 / 12:20 / 16:00 / 22:20).

시세 CSV 열
  subject_kind, subject_code, session, as_of, price, prev_close, change_pct, volume,
  avg_volume_20d, unit, is_provisional, source [, listing_venue]
수급 CSV 열
  subject_kind, subject_code, trade_date, as_of, investor, net_value, net_volume,
  unit, is_provisional, source [, listing_venue]

as_of 는 시간대를 포함한 ISO 시각이다 (예: 2026-12-08T12:20:00+09:00). 시간대가 없으면 거절한다.
change_pct 가 비어 있고 prev_close 가 있으면 여기서 계산한다.

    python publish_quotes.py --quotes quotes.csv              # 검증만
    python publish_quotes.py --quotes quotes.csv --publish    # 적재
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

QUOTE_KINDS = {"instrument", "index", "fx", "rate", "commodity", "future", "crypto"}
SESSIONS = {"pre", "regular", "after", "close", "overnight"}
INVESTORS = {"foreign", "institution", "individual"}


def _f(v):
    return None if v in (None, "") else float(v)


def _bool(v) -> bool:
    if str(v).strip().lower() in ("1", "true", "t", "y", "yes"):
        return True
    if str(v).strip().lower() in ("0", "false", "f", "n", "no"):
        return False
    raise ValueError(f"is_provisional 값이 이상하다: {v!r}")


def _ts(v) -> datetime:
    ts = datetime.fromisoformat(v)
    if ts.tzinfo is None:
        raise ValueError(f"as_of 에 시간대가 없다: {v}")
    return ts


def parse_quotes(rows: list[dict]) -> tuple[list[dict], list[str]]:
    out, errors = [], []
    for n, r in enumerate(rows, start=2):
        try:
            kind, session = r["subject_kind"].strip(), r["session"].strip()
            if kind not in QUOTE_KINDS:
                raise ValueError(f"subject_kind={kind}")
            if session not in SESSIONS:
                raise ValueError(f"session={session}")
            price, prev, chg = _f(r["price"]), _f(r.get("prev_close")), _f(r.get("change_pct"))
            if chg is None and prev:
                chg = round((price - prev) / prev * 100, 4)
            prov = _bool(r["is_provisional"])
            if session == "close" and prov:
                raise ValueError("종가(close)는 잠정일 수 없다")
            out.append({"subject_kind": kind, "subject_code": r["subject_code"].strip(), "session": session,
                        "as_of": _ts(r["as_of"]), "price": price, "prev_close": prev, "change_pct": chg,
                        "volume": _f(r.get("volume")), "avg_volume_20d": _f(r.get("avg_volume_20d")),
                        "unit": r["unit"].strip(), "is_provisional": prov, "source": r["source"].strip(),
                        "listing_venue": (r.get("listing_venue") or "").strip() or None})
        except (KeyError, ValueError) as exc:
            errors.append(f"시세 {n}행: {exc}")
    return out, errors


def parse_flows(rows: list[dict]) -> tuple[list[dict], list[str]]:
    out, errors = [], []
    for n, r in enumerate(rows, start=2):
        try:
            kind, investor = r["subject_kind"].strip(), r["investor"].strip()
            if kind not in ("market", "instrument"):
                raise ValueError(f"subject_kind={kind}")
            if investor not in INVESTORS:
                raise ValueError(f"investor={investor}")
            out.append({"subject_kind": kind, "subject_code": r["subject_code"].strip(),
                        "trade_date": date.fromisoformat(r["trade_date"]), "as_of": _ts(r["as_of"]),
                        "investor": investor, "net_value": _f(r.get("net_value")),
                        "net_volume": _f(r.get("net_volume")), "unit": r["unit"].strip(),
                        "is_provisional": _bool(r["is_provisional"]), "source": r["source"].strip(),
                        "listing_venue": (r.get("listing_venue") or "").strip() or None})
        except (KeyError, ValueError) as exc:
            errors.append(f"수급 {n}행: {exc}")
    return out, errors


# 종목이면 instruments 에서 instrument_id 를 찾는다. 상장시장을 주면 그것으로 좁힌다.
RESOLVE = """(select i.instrument_id from air.instruments i
   where %(subject_kind)s = 'instrument' and i.symbol = %(subject_code)s
     and (%(listing_venue)s::text is null or i.listing_venue = %(listing_venue)s)
     and (i.active_to is null or i.active_to > current_date)
   order by i.active_from desc limit 1)"""

QUOTE_UPSERT = f"""
insert into air.market_quotes (subject_kind, subject_code, instrument_id, session, as_of, price, prev_close,
  change_pct, volume, avg_volume_20d, unit, is_provisional, source)
values (%(subject_kind)s, %(subject_code)s, {RESOLVE}, %(session)s, %(as_of)s, %(price)s, %(prev_close)s,
  %(change_pct)s, %(volume)s, %(avg_volume_20d)s, %(unit)s, %(is_provisional)s, %(source)s)
on conflict (subject_kind, subject_code, session, as_of) do update set
  price = excluded.price, prev_close = excluded.prev_close, change_pct = excluded.change_pct,
  volume = excluded.volume, avg_volume_20d = excluded.avg_volume_20d, unit = excluded.unit,
  is_provisional = excluded.is_provisional, source = excluded.source, observed_at = now()
"""

FLOW_UPSERT = f"""
insert into air.market_flows (subject_kind, subject_code, instrument_id, trade_date, as_of, investor,
  net_value, net_volume, unit, is_provisional, source)
values (%(subject_kind)s, %(subject_code)s, {RESOLVE}, %(trade_date)s, %(as_of)s, %(investor)s,
  %(net_value)s, %(net_volume)s, %(unit)s, %(is_provisional)s, %(source)s)
on conflict (subject_kind, subject_code, investor, as_of) do update set
  net_value = excluded.net_value, net_volume = excluded.net_volume, unit = excluded.unit,
  is_provisional = excluded.is_provisional, source = excluded.source, observed_at = now()
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="시세·수급 적재")
    ap.add_argument("--quotes")
    ap.add_argument("--flows")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args(argv)
    if not args.quotes and not args.flows:
        ap.error("--quotes 또는 --flows 중 하나는 필요하다")

    def read(path):
        with open(path, encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh))

    quotes, q_err = parse_quotes(read(args.quotes)) if args.quotes else ([], [])
    flows, f_err = parse_flows(read(args.flows)) if args.flows else ([], [])
    for e in q_err + f_err:
        print(e, file=sys.stderr)
    print(f"시세 {len(quotes)}행, 수급 {len(flows)}행 검증 통과 / 오류 {len(q_err) + len(f_err)}건")
    if q_err or f_err:
        return 1
    if not args.publish:
        print("검증만 했다. 적재하려면 --publish")
        return 0

    from air_briefing.repository import SupabaseRepository, connect
    conn = connect()
    try:
        repo = SupabaseRepository(conn)
        need = {"market_quotes"} if quotes else set()
        need |= {"market_flows"} if flows else set()
        if need & repo.missing_tables:
            raise SystemExit("시세 테이블이 없다. db/migrations/20_briefing.sql 을 먼저 적용하라.")
        with conn.transaction(), conn.cursor() as cur:
            if quotes:
                cur.executemany(QUOTE_UPSERT, quotes)
            if flows:
                cur.executemany(FLOW_UPSERT, flows)
        print("적재 완료")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
