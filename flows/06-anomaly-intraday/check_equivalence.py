# -*- coding: utf-8 -*-
"""운영판(새벽 기준 + 장중 z)이 검증판(prototype/build_z.py)과 같은 값을 내는지 실데이터로 대조한다.

방법: 표본 종목·최근 거래일 D마다
  1. build_z.run 으로 D 의 분자(num = ε − center)와 척도(scale)를 만든다 (검증판, 전체 데이터)
  2. nightly_baseline.build(asof = D 직전 거래일) 로 기준을 만들고 (운영판, D 이후 데이터는 안 읽는다)
  3. D 의 5분봉을 장중 판정 함수(intraday_core.intraday_z)에 넣어 num, scale 을 다시 만든다
  두 값이 float32 정밀도 안에서 같아야 한다.

사용: set AIR_DATA_ROOT=... && python check_equivalence.py [--codes 005930,000660] [--n 30] [--days 3]
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import intraday_core as core  # noqa: E402
import nightly_baseline as nb  # noqa: E402


def load_build_z():
    spec = importlib.util.spec_from_file_location("build_z", HERE / "prototype" / "build_z.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root")
    ap.add_argument("--codes")
    ap.add_argument("--n", type=int, default=30, help="표본 종목 수 (유니버스에서 고르게)")
    ap.add_argument("--days", type=int, default=3, help="최근 몇 거래일을 대조할지")
    a = ap.parse_args(argv)
    root = nb.data_root(a.data_root)
    th = core.Thresholds.load(nb.DEFAULT_THRESHOLDS)
    if a.codes:
        codes = [c.strip() for c in a.codes.split(",")]
    else:
        u = core.default_universe(root)
        codes = list(u[:: max(1, len(u) // a.n)][: a.n])

    bz = load_build_z()
    beta_tbl = pd.read_parquet(root / "beta_daily.parquet", columns=["code", "date", "beta", "index_code"],
                               filters=[("code", "in", codes)])
    beta_tbl["date"] = pd.to_datetime(beta_tbl["date"])
    idx = {}
    for k in ("001", "101"):
        i = pd.read_parquet(root / "index_daily" / f"{k}.parquet", columns=["date", "close"])
        i["date"] = pd.to_datetime(i["date"])
        idx[k] = np.log(i.drop_duplicates("date", keep="last").set_index("date")["close"].astype(float)).diff()
    px = {p: bz.load(str(root), p)[:2] for p in ("069500", "229200")}
    late = px["069500"][0].index[px["069500"][0]["09:00"].isna()]
    zdir = Path(tempfile.mkdtemp(prefix="z_check_"))
    for c in codes:
        bz.run(str(root), c, beta_tbl, idx, px, late, str(zdir))
    Z = pd.concat([pd.read_parquet(f) for f in zdir.glob("*.parquet")], ignore_index=True)
    days = sorted(Z.day.unique())[-a.days:]
    trade_days = px["069500"][0].index.difference(late)

    worst = {"num": 0.0, "scale": 0.0, "z": 0.0}
    n_cmp = n_missing = 0
    for d in days:
        d = pd.Timestamp(d)
        asof = trade_days[trade_days < d].max()
        df, summ = nb.build(root, th, asof, codes, progress=False)
        print(f"{d.date()}: 기준 {summ['baselines']}종목 (asof {asof.date()}, β {summ['beta_source']})")
        pc, po = core.slot_closes(nb.read_min5(root, "069500", d), d)
        for _, r in df.iterrows():
            row = Z[(Z.code == r.code) & (Z.day == d)]
            if row.empty:
                n_missing += 1     # 검증판이 그날을 판정 대상에서 뺀 경우 (거래량 미달 등 장 마감 후에만 아는 조건)
                continue
            bars = nb.read_min5(root, r.code, d)
            closes, o = core.slot_closes(bars, d)
            center = np.array([np.nan if x is None else x for x in r.center], dtype=float)
            scale = np.array([np.nan if x is None else x for x in r.scale], dtype=float)
            z, eps, _, _ = core.intraday_z(closes, o, pc, po, r.beta, center, scale)
            num_v = row[["n_" + s for s in core.SLOTS]].to_numpy(dtype=float)[0]
            sc_v = row[["s_" + s for s in core.SLOTS]].to_numpy(dtype=float)[0]
            ok = np.isfinite(num_v) & np.isfinite(sc_v)
            if not np.array_equal(ok, np.isfinite(eps - center) & np.isfinite(scale)):
                print("  NaN 위치 다름:", r.code)
            worst["num"] = max(worst["num"], float(np.nanmax(np.abs((eps - center)[ok] - num_v[ok]))))
            worst["scale"] = max(worst["scale"], float(np.nanmax(np.abs(scale[ok] / sc_v[ok] - 1))))
            worst["z"] = max(worst["z"], float(np.nanmax(np.abs(z[ok] - num_v[ok] / sc_v[ok]))))
            n_cmp += 1
    print(f"대조 {n_cmp} 종목·일, 검증판에 없는 종목·일 {n_missing}")
    print(f"최대 차이: 분자 {worst['num']:.2e}, 척도 상대 {worst['scale']:.2e}, z {worst['z']:.2e}")
    ok = n_cmp > 0 and worst["num"] < 1e-6 and worst["scale"] < 1e-5 and worst["z"] < 1e-3
    print("결과:", "일치" if ok else "불일치")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
