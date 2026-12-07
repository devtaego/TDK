# -*- coding: utf-8 -*-
"""새벽 기준 계산: 매일 갱신되는 로컬 5분봉으로 다음 거래일 장중 판정 기준을 만들고 Supabase 에 올린다.

입력 (AIR_DATA_ROOT = 받은 analysis-data/parquet/prices)
  hist_min5/NONE/<코드>.parquet   5분봉 (shared/market-data/11 이 매일 이어 붙인다)
  index_daily/001·101.parquet     지수 일봉 (σ 의 종가 초과수익률)
  beta_daily.parquet              날짜별 β (13_build_beta.py)
  beta_next.parquet               데이터 다음 거래일 β (13_build_beta.py 가 같이 만든다)
  stock_universe_flags.csv, stock_list_full_kiwoom.csv   유니버스, 규모군

출력
  out/baselines/baseline_asof_<YYYYMMDD>.parquet   종목별 β, σ, 슬롯 77개 center·scale
  out/baselines/baseline_asof_<YYYYMMDD>.json      요약 (종목 수, 제외 사유별 수, param_version)
  --publish 이면 Supabase air.intraday_thresholds · air.intraday_baselines 에 upsert (supabase_io.py)

k(시간대×규모군 기준값)는 prototype/thresholds.json 그대로 쓴다. 매일 다시 고르지 않는다:
  k 는 3개월 선택 구간 전체에서 보정한 값이라 하루치 데이터로 바꿀 근거가 없다. 5분봉이 1년 더 쌓이면
  prototype/select_thresholds.py 로 다시 고르고 thresholds.json 을 바꾼다 (param_version 이 바뀐다).

사용
  set AIR_DATA_ROOT=...\\analysis-data\\parquet\\prices
  python nightly_baseline.py                       # 최신 데이터 기준, 파일만
  python nightly_baseline.py --publish             # + Supabase (AIR_ANOMALY_DATABASE_URL)
  python nightly_baseline.py --asof 2026-12-03     # 과거 날짜 기준 (검증용, β 는 beta_daily 의 다음 날 값)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import intraday_core as core  # noqa: E402

DEFAULT_THRESHOLDS = HERE / "prototype" / "thresholds.json"


def data_root(arg: str | None) -> Path:
    root = arg or os.environ.get("AIR_DATA_ROOT")
    if not root:
        sys.exit("AIR_DATA_ROOT 를 설정하거나 --data-root 를 주세요 (analysis-data/parquet/prices)")
    return Path(os.path.expanduser(root)).resolve()


def read_min5(root: Path, code: str, until: pd.Timestamp) -> pd.DataFrame:
    m = pd.read_parquet(root / "hist_min5" / "NONE" / f"{code}.parquet", columns=["ts", "open", "close", "volume"])
    m["ts"] = pd.to_datetime(m["ts"])
    return m[m.ts < until + pd.Timedelta(days=1)]


def latest_complete_day(root: Path) -> pd.Timestamp:
    """대용 ETF(069500)에 15:30 봉이 있는 마지막 날 = 정규장이 끝난 마지막 거래일."""
    p = read_min5(root, core.PROXY_OF_INDEX["001"], pd.Timestamp.max - pd.Timedelta(days=2))
    c, _, _ = core.day_matrix(p)
    return c.index[c["15:30"].notna()].max()


def index_returns(root: Path, until: pd.Timestamp) -> dict:
    out = {}
    for k in core.PROXY_OF_INDEX:
        i = pd.read_parquet(root / "index_daily" / f"{k}.parquet", columns=["date", "close"])
        i["date"] = pd.to_datetime(i["date"])
        i = i[i.date <= until]
        out[k] = np.log(i.drop_duplicates("date", keep="last").set_index("date")["close"].astype(float)).diff()
    return out


def betas(root: Path, codes: list[str], asof: pd.Timestamp):
    """(β 이력 표, 다음 거래일 β 표, β 출처). 다음 거래일 β 는 asof 까지의 데이터로 추정한 값이어야 한다."""
    b = pd.read_parquet(root / "beta_daily.parquet", columns=["code", "date", "beta", "index_code"],
                        filters=[("code", "in", codes)])
    b["date"] = pd.to_datetime(b["date"])
    hist = b[b.date <= asof]
    later = b[b.date > asof]
    if len(later):                                   # 과거 날짜 기준 (검증): 다음 날 β 가 이미 있다
        d = later.date.min()
        nxt = later[later.date == d][["code", "beta", "index_code"]]
        return hist, nxt, f"beta_daily:{d.date()}"
    p = root / "beta_next.parquet"
    if not p.exists():
        sys.exit("beta_next.parquet 이 없습니다. shared/market-data/13_build_beta.py 를 먼저 돌리세요.")
    n = pd.read_parquet(p)
    n["asof_date"] = pd.to_datetime(n["asof_date"])
    got = n.asof_date.max()
    if got != asof:
        sys.exit(f"beta_next.parquet 기준일({got.date()})이 5분봉 마지막 거래일({asof.date()})과 다릅니다. "
                 "10_build_clean_daily.py → 13_build_beta.py 를 다시 돌리세요.")
    return hist, n[n.code.isin(codes)][["code", "beta", "index_code"]], f"beta_next:{asof.date()}"


def build(root: Path, th: core.Thresholds, asof: pd.Timestamp | None = None, codes: list[str] | None = None,
          progress: bool = True):
    asof = pd.Timestamp(asof).normalize() if asof is not None else latest_complete_day(root)
    codes = codes or core.default_universe(root)
    groups = core.size_groups(root)
    hist_b, next_b, beta_src = betas(root, codes, asof)
    next_b = next_b.set_index("code")
    idx = index_returns(root, asof)
    proxy = {}
    for k, p in core.PROXY_OF_INDEX.items():
        c, o, _ = core.day_matrix(read_min5(root, p, asof))
        proxy[k] = (c, o)
    late = core.late_open_days(proxy["001"][0])
    hb = {c: g.set_index("date") for c, g in hist_b.groupby("code")}

    rows, reasons = [], {}
    t0 = time.time()
    for n, code in enumerate(codes):
        why = None
        if code not in next_b.index or not np.isfinite(next_b.at[code, "beta"]):
            why = "no_next_beta"
        elif code not in hb:
            why = "no_beta_history"
        else:
            ic = str(next_b.at[code, "index_code"])
            try:
                c, o, v = core.day_matrix(read_min5(root, code, asof))
                pc, po = proxy[ic]
                h = core.build_history(c, o, v, hb[code].beta, pc, po, idx[ic], late)
                bl, why = core.baseline_at(h, len(h.days))
            except FileNotFoundError:
                bl, why = None, "no_min5_file"
            if bl is not None:
                rows.append({
                    "code": code, "size_group": groups.get(code, core.UNGROUPED), "index_code": ic,
                    "proxy": core.PROXY_OF_INDEX[ic], "beta": float(next_b.at[code, "beta"]),
                    "sigma": bl.sigma, "daily_median": bl.daily_median, "n_daily": bl.n_daily,
                    "n_window": bl.n_window, "last_day": h.days[-1],
                    "center": [None if not np.isfinite(x) else float(x) for x in bl.center],
                    "scale": [None if not np.isfinite(x) else float(x) for x in bl.scale]})
                why = "ok"
        reasons[why] = reasons.get(why, 0) + 1
        if progress and n % 200 == 0:
            print(f"  {n}/{len(codes)} {code} {why} ({time.time() - t0:.0f}s)", flush=True)
    df = pd.DataFrame(rows)
    if len(df):
        df.insert(0, "data_asof", asof)
        df.insert(1, "param_version", th.param_version)
    summary = {"data_asof": str(asof.date()), "param_version": th.param_version, "beta_source": beta_src,
               "universe": len(codes), "baselines": len(df), "reasons": reasons,
               "slots_with_scale_median": int(np.median([sum(x is not None for x in s) for s in df.scale]))
               if len(df) else 0,
               "seconds": round(time.time() - t0, 1)}
    return df, summary


def write_local(df: pd.DataFrame, summary: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"baseline_asof_{summary['data_asof'].replace('-', '')}"
    p = out_dir / f"{stem}.parquet"
    tmp = p.with_name(p.name + ".tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, p)
    (out_dir / f"{stem}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-root")
    ap.add_argument("--thresholds", default=str(DEFAULT_THRESHOLDS))
    ap.add_argument("--out-dir", default=str(HERE / "out" / "baselines"))
    ap.add_argument("--asof", help="이 날까지의 데이터로 다음 거래일 기준을 만든다 (기본: 최신 거래일)")
    ap.add_argument("--codes", help="쉼표로 구분한 종목코드 (기본: 코스피 보통주 전체)")
    ap.add_argument("--publish", action="store_true", help="Supabase 에 올린다 (AIR_ANOMALY_DATABASE_URL)")
    a = ap.parse_args(argv)

    root = data_root(a.data_root)
    th = core.Thresholds.load(a.thresholds)
    codes = [c.strip() for c in a.codes.split(",") if c.strip()] if a.codes else None
    print(f"기준 계산 시작: param_version={th.param_version}", flush=True)
    df, summary = build(root, th, a.asof, codes)
    p = write_local(df, summary, Path(a.out_dir))
    print(json.dumps(summary, ensure_ascii=False))
    print("저장:", p)
    if not len(df):
        sys.exit("기준이 하나도 만들어지지 않았습니다.")
    if a.publish:
        import supabase_io
        with supabase_io.connect() as conn:
            res = supabase_io.publish_baselines(conn, th, df)
        print("Supabase:", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
