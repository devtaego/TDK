# -*- coding: utf-8 -*-
"""흐름 6 ↔ Supabase (AIR 프로젝트, 스키마 air). 테이블: db/migrations/21_intraday_anomaly.sql

연결 문자열은 환경변수 AIR_ANOMALY_DATABASE_URL 로만 받는다. 값은 출력하지 않는다.
(Session pooler URI, sslmode=require. 작업 스케줄러에서는 register_intraday_tasks.ps1 이 DPAPI 로 암호화해 둔다)

함수
  publish_baselines(conn, th, df)        새벽: 기준값 k + 종목별 기준 upsert, 30일 지난 기준 삭제
  load_latest_baselines(conn, day)       장중: 오늘 이전 가장 최근 기준 + 그 param_version 의 k
  insert_signal(conn, alert, ...)        장중: 알림 1건 (같은 종목·날짜·방향·기준판이면 무시)
"""
from __future__ import annotations

import datetime as dt
import os

import numpy as np
import pandas as pd

import intraday_core as core

ENV = "AIR_ANOMALY_DATABASE_URL"
KEEP_DAYS = 30


def connect():
    url = os.environ.get(ENV, "").strip()
    if not url:
        raise SystemExit(f"{ENV} 을 설정하세요 (Supabase AIR 프로젝트 연결 문자열). 값은 출력하지 않습니다.")
    try:
        import psycopg
    except ImportError:
        raise SystemExit('pip install "psycopg[binary]" 가 필요합니다.')
    # autocommit: 장중에는 연결을 오래 쥐고 있으므로 읽기 뒤에 트랜잭션을 열어 두지 않는다. 쓰기는 conn.transaction() 으로 묶는다
    return psycopg.connect(url, connect_timeout=15, autocommit=True)


def _f(x):
    """numpy 값·NaN → 파이썬 float / None."""
    if x is None:
        return None
    x = float(x)
    return x if np.isfinite(x) else None


def _arr(v):
    return [_f(x) for x in v]


def _date(x):
    return pd.Timestamp(x).date()


# ---------------------------------------------------------------------------
# 종목 마스터
# ---------------------------------------------------------------------------
SQL_INSTRUMENTS = """
select distinct on (symbol) symbol, instrument_id
from air.instruments
where listing_venue = 'KRX' and asset_type = 'equity' and active_to is null and symbol = any(%s)
order by symbol, active_from desc
"""


def instrument_ids(conn, codes) -> dict:
    with conn.cursor() as cur:
        cur.execute(SQL_INSTRUMENTS, (list(codes),))
        return {s: str(i) for s, i in cur.fetchall()}


# ---------------------------------------------------------------------------
# 새벽: 기준 올리기
# ---------------------------------------------------------------------------
SQL_THRESHOLD = """
insert into air.intraday_thresholds (param_version, size_group, bucket, slot_from, slot_to, k, budget_k_on)
values (%s, %s, %s, %s, %s, %s, %s)
on conflict (param_version, size_group, bucket) do nothing
"""

SQL_BASELINE = """
insert into air.intraday_baselines
  (instrument_id, data_asof, param_version, size_group, index_code, index_proxy, beta, sigma_daily,
   daily_median, n_daily, n_window, last_day, slot_center, slot_scale)
values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::real[], %s::real[])
on conflict (instrument_id, data_asof, param_version) do update set
  size_group = excluded.size_group, index_code = excluded.index_code, index_proxy = excluded.index_proxy,
  beta = excluded.beta, sigma_daily = excluded.sigma_daily, daily_median = excluded.daily_median,
  n_daily = excluded.n_daily, n_window = excluded.n_window, last_day = excluded.last_day,
  slot_center = excluded.slot_center, slot_scale = excluded.slot_scale, computed_at = now()
"""

SQL_PRUNE = "delete from air.intraday_baselines where data_asof < %s"


def threshold_params(th: core.Thresholds) -> list[tuple]:
    pv = th.param_version
    return [(pv, g, n, a, b, k, th.budget_k_on) for g, n, a, b, k in th.rows()]


def baseline_params(df: pd.DataFrame, ids: dict) -> tuple[list[tuple], list[str]]:
    rows, missing = [], []
    for r in df.itertuples(index=False):
        iid = ids.get(r.code)
        if iid is None:
            missing.append(r.code)
            continue
        rows.append((iid, _date(r.data_asof), r.param_version, r.size_group, r.index_code, r.proxy,
                     _f(r.beta), _f(r.sigma), _f(r.daily_median), int(r.n_daily), int(r.n_window),
                     _date(r.last_day), _arr(r.center), _arr(r.scale)))
    return rows, missing


def publish_baselines(conn, th: core.Thresholds, df: pd.DataFrame, keep_days: int = KEEP_DAYS) -> dict:
    """한 트랜잭션: k 행 → 기준 upsert → 오래된 기준 삭제. 종목 마스터에 없는 종목은 건너뛰고 보고한다."""
    if df.param_version.nunique() != 1 or df.param_version.iloc[0] != th.param_version:
        raise ValueError("기준 파일의 param_version 이 thresholds 와 다르다")
    asof = _date(df.data_asof.max())
    ids = instrument_ids(conn, df.code.tolist())
    rows, missing = baseline_params(df, ids)
    with conn.transaction():
        with conn.cursor() as cur:
            cur.executemany(SQL_THRESHOLD, threshold_params(th))
            cur.executemany(SQL_BASELINE, rows)
            cur.execute(SQL_PRUNE, (asof - dt.timedelta(days=keep_days),))
            pruned = cur.rowcount
    return {"data_asof": str(asof), "param_version": th.param_version, "baselines": len(rows),
            "missing_instruments": missing, "pruned": pruned}


# ---------------------------------------------------------------------------
# 장중: 기준 읽기
# ---------------------------------------------------------------------------
SQL_LATEST = """
select data_asof, param_version, max(computed_at) as computed
from air.intraday_baselines
where data_asof < %s and (%s::text is null or param_version = %s::text)
group by data_asof, param_version
order by data_asof desc, computed desc
limit 1
"""

SQL_LOAD = """
select i.symbol, b.instrument_id, b.size_group, b.index_proxy, b.beta, b.slot_center, b.slot_scale, b.n_window
from air.intraday_baselines b
join air.instruments i using (instrument_id)
where b.data_asof = %s and b.param_version = %s
"""

SQL_K = """
select size_group, bucket, slot_from, slot_to, k, budget_k_on
from air.intraday_thresholds where param_version = %s
"""


def thresholds_from_rows(rows) -> core.Thresholds:
    """intraday_thresholds 행 → Thresholds. 슬롯 순서로 구간을 정렬한다."""
    buckets, kg, budget = {}, {}, None
    for g, n, a, b, k, bud in sorted(rows, key=lambda r: str(r[2])):
        a, b = str(a)[:5], str(b)[:5]
        buckets[n] = [a, b]
        kg.setdefault(g, {})[n] = float(k)
        budget = float(bud)
    k_all = kg.pop(core.UNGROUPED)
    return core.Thresholds.from_dict({"buckets": buckets, "k_by_size_group": kg, "k_all": k_all,
                                      "budget_close_k_on": budget, "tick_floor_m": 0.0})


def load_latest_baselines(conn, day, param_version: str | None = None):
    """반환 (data_asof, Thresholds, {종목: StockBaseline}). 기준이 없으면 SystemExit."""
    day = _date(day)
    with conn.cursor() as cur:
        cur.execute(SQL_LATEST, (day, param_version, param_version))
        got = cur.fetchone()
        if not got:
            raise SystemExit(f"{day} 이전 장중 기준이 Supabase 에 없습니다 (nightly_baseline.py --publish).")
        asof, pv, _ = got
        cur.execute(SQL_K, (pv,))
        th = thresholds_from_rows(cur.fetchall())
        if th.param_version != pv:
            raise SystemExit(f"Supabase 기준값 k 가 param_version {pv} 과 맞지 않습니다 (해시 {th.param_version}).")
        cur.execute(SQL_LOAD, (asof, pv))
        base = {}
        for sym, iid, grp, proxy, beta, center, scale, nw in cur.fetchall():
            base[sym] = core.StockBaseline(
                code=sym, size_group=grp, proxy=proxy, beta=float(beta),
                center=np.array([np.nan if x is None else x for x in center], dtype=float),
                scale=np.array([np.nan if x is None else x for x in scale], dtype=float),
                instrument_id=str(iid), n_window=int(nw))
    return asof, th, base


# ---------------------------------------------------------------------------
# 장중: 알림 넣기
# ---------------------------------------------------------------------------
SQL_SIGNAL = """
insert into air.anomaly_signals
  (instrument_id, trade_date, direction, signal_kind, signal_scope, bar_time, time_bucket, baseline_asof,
   stock_return, raw_return, index_code, index_return, excess_return, beta, z_score,
   baseline_window, baseline_median, baseline_scale, baseline_count, baseline_min_valid,
   threshold_on, threshold_off, cooldown, param_version)
values (%s, %s, %s, 'price', 'intraday', %s, %s, %s,
        %s, %s, %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s,
        %s, null, null, %s)
on conflict (instrument_id, trade_date, direction, param_version) do nothing
returning signal_id
"""


def signal_params(a: dict, day, param_version: str, baseline_asof) -> tuple:
    return (a["instrument_id"], _date(day), a["direction"], a["slot"], a["bucket"], _date(baseline_asof),
            _f(a["stock_return"]), _f(a["raw_return"]), a["index_code"], _f(a["index_return"]),
            _f(a["excess_return"]), _f(a["beta"]), _f(a["z"]),
            core.W_PROF, _f(a["center"]), _f(a["scale"]), a.get("n_window"), int(core.MIN_W_VALID),
            _f(a["k"]), param_version)


def insert_signal(conn, a: dict, day, param_version: str, baseline_asof) -> str | None:
    """새로 넣었으면 signal_id, 이미 있으면 None."""
    if not a.get("instrument_id"):
        raise ValueError(f"{a['code']}: instrument_id 없음 (종목 마스터에 없는 종목)")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(SQL_SIGNAL, signal_params(a, day, param_version, baseline_asof))
            got = cur.fetchone()
    return str(got[0]) if got else None
