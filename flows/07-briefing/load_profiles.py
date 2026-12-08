"""국내 종목 이름·시장·업종 → air.instrument_profiles (키움 ka10099 종목정보 리스트).

instruments 에는 이름이 없다. 브리핑은 "삼성전자" 로 써야 해서 이 표를 채운다.
코스피(mrkt_tp 0)·코스닥(10) 전체를 받아, DB 에 있는 KRX 종목만 넣는다. 약칭(aliases)은 건드리지 않는다.
상장·이름 변경이 있을 때 다시 돌린다 (한 달에 한 번이면 충분).

    python load_profiles.py --out out\\profiles.tsv     # 받기만
    python load_profiles.py --publish                   # 적재 (AIR_BRIEFING_DATABASE_URL)
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from collect_quotes import Kiwoom, load_kiwoom_keys  # noqa: E402

MARKETS = {"0": "KOSPI", "10": "KOSDAQ"}

UPSERT_SQL = """
insert into air.instrument_profiles (instrument_id, name_ko, market, sector_label)
select i.instrument_id, %(name)s, %(market)s, nullif(%(sector)s, '')
from air.instruments i
where i.listing_venue = 'KRX' and i.symbol = %(code)s and i.active_to is null
on conflict (instrument_id) do update set
  name_ko = excluded.name_ko, market = excluded.market, sector_label = excluded.sector_label, updated_at = now()
"""


def rows_of(data: dict, market: str) -> list[dict]:
    return [{"code": r["code"], "name": r["name"].strip(), "market": market, "sector": (r.get("upName") or "").strip()}
            for r in data.get("list", []) if r.get("code") and (r.get("name") or "").strip()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="국내 종목 이름 적재 (ka10099)")
    ap.add_argument("--out")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args(argv)
    kw = Kiwoom(*load_kiwoom_keys())
    rows = []
    for tp, market in MARKETS.items():
        got = rows_of(kw.call("ka10099", "/api/dostk/stkinfo", {"mrkt_tp": tp}), market)
        print(f"{market}: {len(got)}개")
        rows += got
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["code", "name", "market", "sector"], delimiter="\t")
            w.writeheader()
            w.writerows(rows)
    if args.publish:
        from air_briefing.repository import connect
        conn = connect()
        try:
            with conn.transaction(), conn.cursor() as cur:
                cur.executemany(UPSERT_SQL, rows)
            print("적재 완료")
        finally:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
