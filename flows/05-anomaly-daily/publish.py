"""흐름 5 종가 판정 알림 → Supabase air.anomaly_signals (signal_scope = 'close').

올리는 것: 알림 후보 행만 (판정 근거 16컬럼 포함). 전 종목 상태는 로컬 out/daily/<날짜>_status.csv 에 둔다.
같은 종목·날짜·방향·param_version 이면 넣지 않는다 (unique 키). 다시 돌려도 안전하다.
연결 문자열은 환경변수 AIR_ANOMALY_DATABASE_URL (흐름 6 과 같다). 값은 출력하지 않는다.
"""
from __future__ import annotations

import math
import os

import pandas as pd

ENV = "AIR_ANOMALY_DATABASE_URL"

SQL_INSTRUMENTS = """
select distinct on (symbol) symbol, instrument_id
from air.instruments
where listing_venue = 'KRX' and asset_type = 'equity' and active_to is null and symbol = any(%s)
order by symbol, active_from desc
"""

SQL_SIGNAL = """
insert into air.anomaly_signals
  (instrument_id, trade_date, direction, signal_kind, signal_scope,
   stock_return, raw_return, index_code, index_return, excess_return, beta, z_score,
   baseline_window, baseline_median, baseline_scale, baseline_count, baseline_min_valid,
   threshold_on, threshold_off, cooldown, param_version)
values (%s, %s, %s, 'price', 'close',
        %s, %s, %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s,
        %s, %s, %s, %s)
on conflict (instrument_id, trade_date, direction, param_version) do nothing
returning signal_id
"""


def connect():
    url = os.environ.get(ENV, "").strip()
    if not url:
        raise SystemExit(f"{ENV} 을 설정하세요 (Supabase AIR 프로젝트 연결 문자열). 값은 출력하지 않습니다.")
    try:
        import psycopg
    except ImportError:
        raise SystemExit('pip install "psycopg[binary]" 가 필요합니다.')
    return psycopg.connect(url, connect_timeout=15, autocommit=True)


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def signal_params(r, instrument_id: str) -> tuple:
    return (instrument_id, pd.Timestamp(r["date"]).date(), r["direction"],
            _f(r["stock_return"]), _f(r["raw_return"]), r["index_code"], _f(r["index_return"]),
            _f(r["excess_return"]), _f(r["beta"]), _f(r["z_score"]),
            int(r["baseline_window"]), _f(r["baseline_median"]), _f(r["baseline_scale"]),
            int(r["baseline_count"]), int(r["baseline_min_valid"]),
            _f(r["threshold_on"]), _f(r["threshold_off"]), int(r["cooldown"]), r["param_version"])


def publish_candidates(conn, cands: pd.DataFrame) -> dict:
    """알림 후보를 넣는다. 반환: 새로 넣음 / 이미 있음 / 종목 마스터에 없음."""
    if cands.empty:
        return {"inserted": 0, "duplicate": 0, "missing_instruments": []}
    with conn.cursor() as cur:
        cur.execute(SQL_INSTRUMENTS, (sorted(set(cands["code"])),))
        ids = {s: str(i) for s, i in cur.fetchall()}
    inserted = duplicate = 0
    missing = sorted(set(cands["code"]) - set(ids))
    with conn.transaction():
        with conn.cursor() as cur:
            for _, r in cands.iterrows():
                if r["code"] not in ids:
                    continue
                cur.execute(SQL_SIGNAL, signal_params(r, ids[r["code"]]))
                if cur.fetchone():
                    inserted += 1
                else:
                    duplicate += 1
    return {"inserted": inserted, "duplicate": duplicate, "missing_instruments": missing}
