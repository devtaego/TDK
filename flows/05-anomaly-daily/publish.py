"""흐름 5 종가 판정 알림 → Supabase air.anomaly_signals (signal_scope = 'close').

올리는 것: 알림 후보 행 (판정 근거 16컬럼 포함), 그리고 판정한 거래일마다 실행 기록 1행(air.anomaly_runs)과
보류 종목(air.anomaly_holds, 마이그레이션 31, 2026-12-10). 정상 종목 상태는 로컬 out/daily/<날짜>_status.csv 에만 둔다.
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


SQL_RUN = """
insert into air.anomaly_runs
  (signal_scope, trade_date, param_version, universe_count, normal_count, alert_count, hold_count, finished_at)
values ('close', %s, %s, %s, %s, %s, %s, now())
on conflict (signal_scope, trade_date, param_version) do update set
  universe_count = excluded.universe_count, normal_count = excluded.normal_count,
  alert_count = excluded.alert_count, hold_count = excluded.hold_count, finished_at = now()
"""

SQL_HOLDS_CLEAR = """
delete from air.anomaly_holds where signal_scope = 'close' and trade_date = %s and param_version = %s
"""

SQL_HOLD = """
insert into air.anomaly_holds
  (signal_scope, trade_date, param_version, instrument_id, symbol, reason, baseline_count, baseline_min_valid)
values ('close', %s, %s, %s, %s, %s, %s, %s)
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


def hold_reason(r) -> str:
    """보류 이유. no_data = 그날 시세 행 없음, no_value = 그날 초과수익률 없음(거래량 10주 이하·정규장 종가 없음·거래정지),
    short_history = 기준선 유효 값이 min_valid 미만."""
    if r["status"] == "no_data":
        return "no_data"
    if _f(r.get("excess_return")) is None:
        return "no_value"
    return "short_history"


def _i(x):
    x = _f(x)
    return None if x is None else int(x)


def publish_run(conn, day, status: pd.DataFrame, param_version: str) -> dict:
    """판정한 거래일의 실행 기록과 보류 종목을 올린다. 다시 돌리면 실행 행은 덮어쓰고 보류 행은 바꿔 넣는다.
    status: daily_check.judge_day 의 전 종목 상태 (status = normal / alert / hold / no_data)."""
    d = pd.Timestamp(day).date()
    st = status["status"] if len(status) else pd.Series(dtype=str)
    holds = status[st.isin(["hold", "no_data"])] if len(status) else status
    counts = (len(status), int((st == "normal").sum()), int((st == "alert").sum()), len(holds))
    ids = {}
    if len(holds):
        with conn.cursor() as cur:
            cur.execute(SQL_INSTRUMENTS, (sorted(set(holds["code"])),))
            ids = {s: str(i) for s, i in cur.fetchall()}
    missing = sorted(set(holds["code"]) - set(ids)) if len(holds) else []
    reasons: dict[str, int] = {}
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(SQL_RUN, (d, param_version, *counts))
            cur.execute(SQL_HOLDS_CLEAR, (d, param_version))
            for _, r in holds.iterrows():
                if r["code"] not in ids:
                    continue
                why = hold_reason(r)
                reasons[why] = reasons.get(why, 0) + 1
                cur.execute(SQL_HOLD, (d, param_version, ids[r["code"]], r["code"], why,
                                       _i(r.get("baseline_count")), _i(r.get("baseline_min_valid"))))
    return {"universe": counts[0], "normal": counts[1], "alert": counts[2], "hold": counts[3],
            "hold_reasons": reasons, "missing_instruments": missing}
