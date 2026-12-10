"""공시 반응 측정 v1 — (공시 유형, 규모) 칸별 반응 배율.

거시 발표의 (family, 업종지수) 측정을 공시로 옮긴 것이다. 공시는 한 종목에 떨어지므로
업종지수가 아니라 **공시 낸 종목 자신의 시장조정 AR/CAR** 을 재고, 칸으로 모은다.

한 건:
  종목 수익률 = α + β × 소속 시장 수익률 (코스피 001 / 코스닥 101)
  추정 구간: 반영 거래일 T 기준 T-272 ~ T-21 (최대 252일, 최소 120일). T-20 ~ T-1 은 비운다
  기준선에서 뺀 날: 그 종목의 공시 반영일(넓은 목록), 점프일(|r|>30.5%)과 이후 5거래일, 거래량 10주 이하
  AR = r_T − (α + β m_T),  CAR2 = AR_T + AR_T+1
  배율 = |AR| ÷ 추정 구간 잔차 |e| 중앙값 (2일은 연속 두 날 합의 |·| 중앙값)
반영 거래일: DART 웹 게시 시각 15:30 전이면 당일, 이후·시각 없음이면 다음 거래일 (sector_disclosure.effective_trading_day)
규모: 사전 60거래일 평균 거래대금(T-1까지, 최소 20일)의 시장 내 순위. 1~100 대형, 101~300 중형, 나머지 소형 (KRX 규모지수 구조를 따름)
단독(isolated): 같은 종목의 다른 주가영향 공시(넓은 목록)가 [T-1, T+h-1] 에 없다
위약(placebo): 같은 모형으로 T-10(추정 구간 밖, 공시 없는 날) 배율. 귀무 수준 참고값
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path
import numpy as np, pandas as pd, duckdb

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from sector_disclosure import is_price_impact_report, _normalize, effective_trading_day  # noqa: E402

RULE_VERSION = "disclosure-reaction-v1"
EST_GAP, EST_MAX, EST_MIN = 20, 252, 120
PAIR_MIN = 60
JUMP, JUMP_AFTER = 0.305, 5
SIZE_RANKS = (100, 300)
CELL_MIN, CLUSTER_MIN = 30, 10
BOOT, SEED = 4000, 20261207
SURVIVORSHIP_FLAG = 0.10  # 공시의 10% 이상이 지금 목록에 없는 회사면 표시
EXCLUDE = ("정정", "결과보고서", "자회사의주요경영사항", "종속회사의주요경영사항", "매매거래정지", "연장결정", "전망")


def event_type(report_nm: str):
    n = _normalize(report_nm)
    if any(k in n for k in EXCLUDE):
        return None
    if "영업(잠정)실적" in n: return "잠정실적"
    if "결산실적공시예고" in n: return "실적예고"
    if "공급계약체결" in n: return "공급계약체결"
    if "공급계약해지" in n: return "공급계약해지"
    if "배당결정" in n: return "배당"
    if "유무상증자" in n: return None
    if "유상증자결정" in n: return "유상증자"
    if "무상증자결정" in n: return "무상증자"
    if "감자결정" in n: return "감자"
    if "자기주식취득결정" in n: return "자사주취득"
    if "자기주식처분결정" in n: return "자사주처분"
    if "신탁계약체결결정" in n: return "자사주신탁체결"
    if "신탁계약해지결정" in n: return "자사주신탁해지"
    # 2026-12-10 추가: 앱 자체 측정에서 평소보다 크게 움직이던 유형을 같은 방법(위약 T-10 대비)으로 다시 잰다
    if "전환사채권발행결정" in n: return "전환사채발행"
    if "신주인수권부사채권발행결정" in n: return "신주인수권부사채발행"
    if "신규시설투자" in n: return "신규시설투자"
    return None


def load_panel(data_root: Path):
    prices = data_root / "parquet" / "prices"
    sl = pd.read_csv(prices / "stock_list_full_kiwoom.csv", dtype=str, encoding="utf-8-sig")
    sl = sl[sl.marketName.isin(["거래소", "코스닥"]) & (sl.companyClassName.fillna("") != "스팩")]
    market_of = dict(zip(sl.code, np.where(sl.marketName == "거래소", "001", "101")))
    cur_size = dict(zip(sl.code, sl.upSizeName))
    cl = pd.read_parquet(prices / "daily_clean.parquet",
                         columns=["code", "date", "close_regular", "vol_ok", "etf_etn", "spac", "fund", "low_vol_stock"])
    bad = cl.groupby("code")[["etf_etn", "spac", "fund", "low_vol_stock"]].any().any(axis=1)
    keep = [c for c in bad.index[~bad] if c in market_of]
    cl = cl[cl.code.isin(keep)]
    idx = {k: pd.read_parquet(prices / "index_daily" / f"{k}.parquet", columns=["date", "close"]).set_index("date")["close"]
           for k in ("001", "101")}
    start = cl.date.min()
    cal = idx["001"].index[idx["001"].index >= start].sort_values()
    close = cl.pivot(index="date", columns="code", values="close_regular").reindex(cal)
    volok = cl.pivot(index="date", columns="code", values="vol_ok").reindex(cal).astype("boolean").fillna(False).astype(bool)
    r = close / close.shift(1) - 1
    r = r.where(volok)
    mret = {k: (s.reindex(cal) / s.reindex(cal).shift(1) - 1) for k, s in idx.items()}
    amt = {}
    for c in close.columns:
        p = prices / "hist_daily" / f"{c}.parquet"
        if p.exists():
            a = pd.read_parquet(p, columns=["date", "amount_mil"]).drop_duplicates("date").set_index("date")["amount_mil"]
            amt[c] = a
    amount = pd.DataFrame(amt).reindex(cal)
    avg60 = amount.rolling(60, min_periods=20).mean().shift(1)
    size = pd.DataFrame(index=cal, columns=close.columns, dtype=object)
    for k in ("001", "101"):
        cols = [c for c in close.columns if market_of[c] == k and c in avg60.columns]
        rk = avg60[cols].rank(axis=1, ascending=False, method="first")
        lab = np.where(rk <= SIZE_RANKS[0], "대형", np.where(rk <= SIZE_RANKS[1], "중형", "소형"))
        lab = pd.DataFrame(lab, index=cal, columns=cols).where(rk.notna())
        size[cols] = lab
    return cal, r, mret, market_of, cur_size, size


def load_disclosures(duck_root: Path, cal, universe):
    with duckdb.connect(str(duck_root / "dart_all.duckdb"), read_only=True) as c:
        raw = c.execute("select rcept_no,stock_code,rcept_dt,report_nm from dart_list where stock_code<>''").df()
    with duckdb.connect(str(duck_root / "dart_web_time.duckdb"), read_only=True) as c:
        t = c.execute("select rcept_no, market_disclosed_at as disclosed_at, source from dart_web_time").df()
    raw = raw[raw.stock_code.isin(universe)].copy()
    raw["broad"] = raw.report_nm.map(is_price_impact_report)
    raw["type"] = raw.report_nm.map(event_type)
    raw = raw[raw.broad | raw.type.notna()].reset_index(drop=True)
    raw["disc_date"] = pd.to_datetime(raw.rcept_dt, format="%Y%m%d")
    raw = raw.merge(t.drop_duplicates("rcept_no"), on="rcept_no", how="left")
    raw["disclosed_at"] = pd.to_datetime(raw.disclosed_at)
    raw["date"] = effective_trading_day(raw, cal)
    return raw.dropna(subset=["date"])


def measure(cal, r, mret, market_of, size, cur_size, raw):
    pos = {d: i for i, d in enumerate(cal)}
    codes = list(r.columns); cpos = {c: j for j, c in enumerate(codes)}
    R = r.to_numpy(float); n = len(cal)
    M = {k: v.to_numpy(float) for k, v in mret.items()}
    D = np.zeros(R.shape, bool)
    for c, d in zip(raw.stock_code, raw.date):
        D[pos[d], cpos[c]] = True
    J = np.abs(R) > JUMP
    Jx = J.copy()
    for k in range(1, JUMP_AFTER + 1):
        Jx[k:] |= J[:-k]
    S = size.to_numpy(object)
    ev = raw[raw.type.notna()].groupby(["stock_code", "date", "type"], as_index=False).agg(
        n_reports=("rcept_no", "size"), rcept_no=("rcept_no", "first"),
        timed=("disclosed_at", lambda s: bool(s.notna().any())))
    types_per_day = raw.groupby(["stock_code", "date"]).size()  # 넓은 목록 + 유형 목록 건수
    typed_per_day = raw[raw.type.notna()].groupby(["stock_code", "date"]).type.nunique()
    broad_untyped = raw[raw.broad & raw.type.isna()].groupby(["stock_code", "date"]).size()
    rows = []
    for e in ev.itertuples(index=False):
        j = cpos[e.stock_code]; t = pos[e.date]; m = M[market_of[e.stock_code]]
        rec = {"stock_code": e.stock_code, "date": e.date, "type": e.type, "n_reports": e.n_reports,
               "rcept_no": e.rcept_no, "timed": e.timed, "market": market_of[e.stock_code],
               "size": S[t, j], "size_current": {"대형주": "대형", "중형주": "중형", "소형주": "소형"}.get(cur_size.get(e.stock_code))}
        lo, hi = max(0, t - EST_GAP - EST_MAX), t - EST_GAP
        if hi - lo < EST_MIN:
            rec["status"] = "short_history"; rows.append(rec); continue
        y, x = R[lo:hi, j], m[lo:hi]
        ok = np.isfinite(y) & np.isfinite(x) & ~D[lo:hi, j] & ~Jx[lo:hi, j]
        if ok.sum() < EST_MIN:
            rec["status"] = "short_history"; rows.append(rec); continue
        xb, yb = x[ok], y[ok]
        beta = np.cov(xb, yb, ddof=1)[0, 1] / np.var(xb, ddof=1); alpha = yb.mean() - beta * xb.mean()
        e_all = y - alpha - beta * x
        b1 = np.median(np.abs(e_all[ok]))
        pair = ok[:-1] & ok[1:]
        b2 = np.median(np.abs(e_all[:-1][pair] + e_all[1:][pair])) if pair.sum() >= PAIR_MIN else np.nan
        rec.update(alpha=alpha, beta=beta, n_est=int(ok.sum()), base1=b1, base2=b2)
        def ar(i):
            return R[i, j] - alpha - beta * m[i] if 0 <= i < n else np.nan
        a0, a1 = ar(t), ar(t + 1)
        rec["ar1"] = a0; rec["car2"] = a0 + a1
        rec["ratio1"] = abs(a0) / b1 if b1 > 0 else np.nan
        rec["ratio2"] = abs(a0 + a1) / b2 if (b2 > 0) else np.nan
        same_day_other = (typed_per_day.get((e.stock_code, e.date), 1) > 1) or ((e.stock_code, e.date) in broad_untyped.index)
        prev = t > 0 and D[t - 1, j]
        nxt = t + 1 < n and D[t + 1, j]
        rec["isolated1"] = bool(not same_day_other and not prev)
        rec["isolated2"] = bool(not same_day_other and not prev and not nxt)
        p = t - 10
        if p - 1 >= 0 and not D[p - 1:p + 2, j].any():
            pa0, pa1 = ar(p), ar(p + 1)
            rec["placebo1"] = abs(pa0) / b1 if b1 > 0 else np.nan
            rec["placebo2"] = abs(pa0 + pa1) / b2 if b2 > 0 else np.nan
        rec["status"] = "measured" if np.isfinite(a0) else "no_trade_on_T"
        rows.append(rec)
    return pd.DataFrame(rows)


def wmedian_boot(values, groups, weights_by_group):
    """values 를 groups(날짜 번호)로 묶어, 날짜 재표집 가중치 행렬(rep × 날짜)로 가중 중앙값들을 낸다."""
    o = np.argsort(values); v = values[o]; g = groups[o]
    W = weights_by_group[:, g]  # rep × n
    cw = np.cumsum(W, axis=1); half = cw[:, -1:] / 2
    k = (cw < half).sum(axis=1)
    return v[np.minimum(k, len(v) - 1)]


def _z_p(est, boot):
    """부트스트랩 표준오차로 z, 양측 p (정규근사). 2,000~4,000회로는 작은 p 를 백분위로 못 가르므로 정규근사를 쓴다."""
    from math import erfc, sqrt
    se = float(np.std(boot, ddof=1))
    if not np.isfinite(se) or se <= 0:
        return np.nan, np.nan, np.nan
    z = est / se
    return se, z, erfc(abs(z) / sqrt(2))


def summarise(ev, horizon, cohort, size_col="size"):
    """칸별 요약과 두 종류의 검정.
    vs_placebo: 칸의 배율 중앙값 − 같은 사건들의 위약(T-10) 배율 중앙값 > 0 인가 (같은 날짜 재표집으로 함께 뽑는다)
    size_diff : 같은 유형에서 소형 − 대형 배율 중앙값 ≠ 0 인가"""
    rcol, acol, pcol = (f"ratio{horizon}", "ar1" if horizon == 1 else "car2", f"placebo{horizon}")
    d = ev[(ev.status == "measured") & ev[rcol].notna() & ev[size_col].notna()]
    if cohort == "isolated":
        d = d[d[f"isolated{horizon}"]]
    rng = np.random.default_rng(SEED + horizon)
    out = []
    for typ, g in d.groupby("type"):
        dates = pd.Index(g.date.unique())
        W = rng.multinomial(len(dates), np.full(len(dates), 1 / len(dates)), size=BOOT).astype(float)
        meds, pboots = {}, {}
        for sz in ["대형", "중형", "소형", "전체"]:
            h = g if sz == "전체" else g[g[size_col] == sz]
            row = {"type": typ, "size": sz, "horizon": horizon, "cohort": cohort, "size_basis": size_col,
                   "test": "vs_placebo", "n": len(h), "n_dates": h.date.nunique()}
            if len(h):
                v = h[rcol].to_numpy(); a = h[acol].to_numpy()
                row.update(median_ratio=float(np.median(v)), median_abs_ar=float(np.median(np.abs(a))),
                           mean_ar=float(np.mean(a)), median_ar=float(np.median(a)), share_up=float((a > 0).mean()),
                           share_ratio_gt2=float((v > 2).mean()))
                hp = h[h[pcol].notna()]
                row["placebo_median"] = float(hp[pcol].median()) if len(hp) else np.nan
                if len(h) >= CELL_MIN and row["n_dates"] >= CLUSTER_MIN:
                    gi = dates.get_indexer(h.date)
                    hb = wmedian_boot(v, gi, W); meds[sz] = hb
                    row["ci_low"], row["ci_high"] = np.percentile(hb, [2.5, 97.5]).tolist()
                    row["status"] = "measured"
                    if len(hp) >= CELL_MIN:
                        pb = wmedian_boot(hp[pcol].to_numpy(), dates.get_indexer(hp.date), W)
                        rb = wmedian_boot(hp[rcol].to_numpy(), dates.get_indexer(hp.date), W)
                        est = float(hp[rcol].median() - hp[pcol].median())
                        row["excess"] = est
                        row["relative"] = float(hp[rcol].median() / hp[pcol].median())
                        row["se"], row["z"], row["p"] = _z_p(est, rb - pb)
                        if sz in ("소형", "대형"):
                            pboots[sz] = (rb, pb, float(hp[rcol].median()), float(hp[pcol].median()))
                else:
                    row["status"] = "insufficient"
            out.append(row)
        if "소형" in meds and "대형" in meds:
            diff = meds["소형"] - meds["대형"]
            est = float(np.median(g[g[size_col] == "소형"][rcol]) - np.median(g[g[size_col] == "대형"][rcol]))
            se, z, pv = _z_p(est, diff)
            out.append({"type": typ, "size": "소형−대형", "horizon": horizon, "cohort": cohort, "size_basis": size_col,
                        "test": "size_diff", "median_ratio": est, "ci_low": float(np.percentile(diff, 2.5)),
                        "ci_high": float(np.percentile(diff, 97.5)), "se": se, "z": z, "p": pv, "status": "difference"})
        if "소형" in pboots and "대형" in pboots:
            (rs, ps, mrs, mps), (rl, pl, mrl, mpl) = pboots["소형"], pboots["대형"]
            # 덧셈: (배율−위약)소형 − (배율−위약)대형
            est = (mrs - mps) - (mrl - mpl)
            boot = (rs - ps) - (rl - pl)
            se, z, pv = _z_p(est, boot)
            out.append({"type": typ, "size": "소형−대형", "horizon": horizon, "cohort": cohort, "size_basis": size_col,
                        "test": "size_diff_excess", "median_ratio": est, "ci_low": float(np.percentile(boot, 2.5)),
                        "ci_high": float(np.percentile(boot, 97.5)), "se": se, "z": z, "p": pv, "status": "difference"})
            # 곱셈: log(배율/위약)소형 − log(배율/위약)대형. 표시는 exp (1 이면 차이 없음)
            with np.errstate(divide="ignore", invalid="ignore"):
                lboot = np.log(rs / ps) - np.log(rl / pl)
            lboot = lboot[np.isfinite(lboot)]
            lest = float(np.log(mrs / mps) - np.log(mrl / mpl))
            se, z, pv = _z_p(lest, lboot)
            out.append({"type": typ, "size": "소형÷대형", "horizon": horizon, "cohort": cohort, "size_basis": size_col,
                        "test": "size_diff_relative", "median_ratio": float(np.exp(lest)),
                        "ci_low": float(np.exp(np.percentile(lboot, 2.5))), "ci_high": float(np.exp(np.percentile(lboot, 97.5))),
                        "se": se, "z": z, "p": pv, "status": "difference"})
    return out


def adjust(cells: pd.DataFrame) -> pd.DataFrame:
    """검정 묶음(horizon × cohort × size_basis × test)마다 Holm(가족오류율)과 BH(거짓발견율) 보정."""
    cells = cells.copy(); cells["p_holm"] = np.nan; cells["p_bh"] = np.nan
    has = cells.p.notna()
    for _, idx in cells[has].groupby(["horizon", "cohort", "size_basis", "test"]).groups.items():
        p = cells.loc[idx, "p"].to_numpy(); m = len(p); o = np.argsort(p)
        holm = np.minimum(1, np.maximum.accumulate((m - np.arange(m)) * p[o]))
        bh = np.minimum(1, np.minimum.accumulate(((m / np.arange(1, m + 1)) * p[o])[::-1])[::-1])
        ph = np.empty(m); pb = np.empty(m); ph[o] = holm; pb[o] = bh
        cells.loc[idx, "p_holm"] = ph; cells.loc[idx, "p_bh"] = pb
        cells.loc[idx, "family_size"] = m
    return cells


def survivorship(duck_root: Path, data_root: Path) -> pd.DataFrame:
    """유형별로 지금 종목 목록에 없는(상장폐지·합병 등) 회사의 공시 비율. 이 회사들은 가격이 없어 측정에서 빠진다.
    DART 는 폐지 회사의 corp_cls 를 E 로 바꾸고 stock_code 는 남긴다."""
    with duckdb.connect(str(duck_root / "dart_all.duckdb"), read_only=True) as c:
        d = c.execute("select stock_code, report_nm from dart_list where stock_code<>'' and corp_cls in ('Y','K','E')").df()
    d["type"] = d.report_nm.map(event_type); d = d[d.type.notna()]
    sl = pd.read_csv(data_root / "parquet" / "prices" / "stock_list_full_kiwoom.csv", dtype=str, encoding="utf-8-sig")
    d["gone"] = ~d.stock_code.isin(set(sl.code))
    t = d.groupby("type").gone.agg(["size", "mean"]).rename(columns={"size": "dart_n", "mean": "delisted_share"})
    t["survivorship_risk"] = t.delisted_share >= SURVIVORSHIP_FLAG
    return t.reset_index()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--duck-root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--step", choices=["events", "summary", "all"], default="all")
    a = ap.parse_args(); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if a.step in ("events", "all"):
        cal, r, mret, market_of, cur_size, size = load_panel(Path(a.data_root))
        raw = load_disclosures(Path(a.duck_root), cal, set(r.columns))
        ev = measure(cal, r, mret, market_of, size, cur_size, raw)
        ev.to_parquet(out / "events.parquet", index=False)
        print("events", len(ev), ev.status.value_counts().to_dict(), f"{time.time()-t0:.0f}s")
    if a.step in ("summary", "all"):
        ev = pd.read_parquet(out / "events.parquet")
        rows = []
        for h in (1, 2):
            for coh in ("isolated", "all"):
                rows += summarise(ev, h, coh)
            rows += summarise(ev, h, "isolated", size_col="size_current")
        cells = adjust(pd.DataFrame(rows))
        surv = survivorship(Path(a.duck_root), Path(a.data_root))
        cells = cells.merge(surv, on="type", how="left")
        surv.to_csv(out / "survivorship.csv", index=False, encoding="utf-8-sig")
        cells.to_csv(out / "cells.csv", index=False, encoding="utf-8-sig")
        manifest = {"rule_version": RULE_VERSION, "events": int(len(ev)),
                    "status": ev.status.value_counts().to_dict(),
                    "date_range": [str(ev.date.min().date()), str(ev.date.max().date())],
                    "params": {"est_gap": EST_GAP, "est_max": EST_MAX, "est_min": EST_MIN, "jump": JUMP,
                               "size_ranks": SIZE_RANKS, "cell_min": CELL_MIN, "cluster_min": CLUSTER_MIN,
                               "bootstrap": BOOT, "seed": SEED, "survivorship_flag": SURVIVORSHIP_FLAG, "multiple_testing": "holm+bh per (horizon,cohort,size_basis,test)", "exclude_keywords": EXCLUDE}}
        (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print("cells", len(cells), f"{time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
