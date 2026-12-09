# -*- coding: utf-8 -*-
"""이상치 판정 대상 종목(유니버스)을 Supabase air.anomaly_universe 에 올린다 (db/migrations/28_anomaly_universe.sql).

앱은 이 목록에 있는 종목은 자체 판정을 하지 않고 팀 판정만 쓴다. 목록 전체를 바꿔 넣는다 (빠진 종목은 지운다).
연결 문자열은 환경변수 AIR_ANOMALY_DATABASE_URL 로만 받고 출력하지 않는다.

사용 (AIR_DATA_ROOT = analysis-data/parquet/prices)
  python publish_universe.py              # 목록만 계산해 보여준다
  python publish_universe.py --publish    # + Supabase
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from air_anomaly.universe import kospi_common  # noqa: E402

ENV = "AIR_ANOMALY_DATABASE_URL"
UNIVERSE = "kospi_common"
MAX_MISSING = 5  # 종목 마스터에 없는 종목이 이보다 많으면 올리지 않는다 (마스터 적재가 먼저)

SQL_IDS = """
select distinct on (symbol) symbol, instrument_id
from air.instruments
where listing_venue = 'KRX' and asset_type = 'equity' and active_to is null and symbol = any(%s)
order by symbol, active_from desc
"""
SQL_UPSERT = """
insert into air.anomaly_universe (universe, instrument_id, symbol, index_code, asof)
values (%s, %s, %s, %s, %s)
on conflict (universe, instrument_id) do update
  set symbol = excluded.symbol, index_code = excluded.index_code, asof = excluded.asof, published_at = now()
"""
SQL_PRUNE = "delete from air.anomaly_universe where universe = %s and not (instrument_id = any(%s::uuid[]))"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args()
    root = os.environ.get("AIR_DATA_ROOT")
    if not root:
        sys.exit("AIR_DATA_ROOT 를 설정하세요 (analysis-data/parquet/prices)")
    rows = kospi_common(Path(root))
    asof = dt.date.today()
    print(f"{UNIVERSE}: {len(rows)}종목 (기준 {asof})")
    if not args.publish:
        return
    url = os.environ.get(ENV, "").strip()
    if not url:
        sys.exit(f"{ENV} 을 설정하세요. 값은 출력하지 않습니다.")
    import psycopg
    with psycopg.connect(url, connect_timeout=15) as conn:
        with conn.cursor() as cur:
            cur.execute(SQL_IDS, ([r["code"] for r in rows],))
            ids = {s: str(i) for s, i in cur.fetchall()}
            missing = [r["code"] for r in rows if r["code"] not in ids]
            if len(missing) > MAX_MISSING:
                sys.exit(f"종목 마스터(air.instruments)에 없는 종목 {len(missing)}개: {missing[:10]} … 올리지 않았다")
            keep = [r for r in rows if r["code"] in ids]
            cur.executemany(SQL_UPSERT, [(UNIVERSE, ids[r["code"]], r["code"], r["index"], asof) for r in keep])
            cur.execute(SQL_PRUNE, (UNIVERSE, [ids[r["code"]] for r in keep]))
            pruned = cur.rowcount
            cur.execute("select count(*) from air.anomaly_universe where universe = %s", (UNIVERSE,))
            total = cur.fetchone()[0]
        conn.commit()
    print(f"Supabase: {len(keep)}종목 올림, 빠진 종목 {pruned}개 지움, 지금 {total}종목"
          + (f" (마스터에 없어 뺌: {missing})" if missing else ""))


if __name__ == "__main__":
    main()
