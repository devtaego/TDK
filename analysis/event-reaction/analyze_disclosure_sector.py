"""공시 반응 측정 v2 — (공시 유형, 섹터[, 규모]) 칸.

v1(analyze_disclosure_reaction.py)의 events.parquet 를 읽는다. 사건 단위 측정은 다시 하지 않는다.

칸 구성 (2026-12-08 결정, v1 초과분 검정 근거):
  자사주취득·자사주신탁체결  → (유형, 섹터, 규모)
  나머지 유형                → (유형, 섹터)
섹터 = 현재 ka10099 업종명 → 업종지수 코드 (shared/universe/sector_index_map.json). 거시 분석과 같은 키다.

칸의 반응 = 평소 대비 배수 = 칸 배율 중앙값 ÷ 같은 사건들의 위약(T-10) 배율 중앙값.
  거시 분석의 배율(대조일 기준, 귀무 1)과 눈금을 맞추려고 위약으로 나눈다.
  **별점은 매기지 않는다** (2026-12-08 결정, 마이그레이션 23). 배수·95% 구간·표본 수를 그대로 낸다.
표본 부족(30건·10개 날짜 미만) 칸은 (유형[, 규모]) → (유형) 순으로 넓혀 채우고 basis 에 남긴다.
섹터가 의미 있는지: 유형(×규모)마다 섹터 이름표를 사건 단위로 섞는 순열검정 (평소 대비 배수의 섹터 간 흩어짐).
"""
from __future__ import annotations
import argparse, json, sys
from math import erfc, sqrt
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

RULE_VERSION = "disclosure-sector-v1"
SIZE_TYPES = ("자사주취득", "자사주신탁체결")
CELL_MIN, CLUSTER_MIN = 30, 10
BOOT, PERM, SEED = 2000, 2000, 20261208
SECTOR_MAP = HERE.parent.parent / "shared" / "universe" / "sector_index_map.json"


def attach_sector(ev: pd.DataFrame, stock_list: Path) -> pd.DataFrame:
    sl = pd.read_csv(stock_list, dtype=str, encoding="utf-8-sig")
    bm = json.loads(SECTOR_MAP.read_text(encoding="utf-8"))["by_market"]
    sl["sector"] = [bm.get(str(m), {}).get(u) for m, u in zip(sl.marketCode, sl.upName)]
    names = json.loads((HERE / "sector_names.json").read_text(encoding="utf-8"))
    ev = ev.merge(sl[["code", "sector"]], left_on="stock_code", right_on="code", how="left").drop(columns="code")
    ev["sector_name"] = ev.sector.map(names)
    return ev


def wmedian_boot(values, groups, W):
    o = np.argsort(values); v = values[o]
    cw = np.cumsum(W[:, groups[o]], axis=1); half = cw[:, -1:] / 2
    k = (cw < half).sum(axis=1)
    return v[np.minimum(k, len(v) - 1)]


def cell_stats(h, dates, W, rcol, pcol):
    row = {"n": len(h), "n_dates": h.date.nunique()}
    hp = h[h[pcol].notna() & (h[pcol] > 0)]
    row["n_paired"] = len(hp)
    if not len(hp):
        return row
    mr, mp = float(hp[rcol].median()), float(hp[pcol].median())
    row.update(median_ratio=float(h[rcol].median()), placebo_median=mp, relative=mr / mp if mp > 0 else np.nan)
    if len(hp) >= CELL_MIN and hp.date.nunique() >= CLUSTER_MIN:
        gi = dates.get_indexer(hp.date)
        rb = wmedian_boot(hp[rcol].to_numpy(), gi, W); pb = wmedian_boot(hp[pcol].to_numpy(), gi, W)
        with np.errstate(divide="ignore", invalid="ignore"):
            lb = np.log(rb / pb)
        lb = lb[np.isfinite(lb)]
        row["ci_low"], row["ci_high"] = np.exp(np.percentile(lb, [2.5, 97.5])).tolist()
        se = float(np.std(lb, ddof=1)); z = np.log(row["relative"]) / se if se > 0 else np.nan
        row.update(z=z, p=erfc(abs(z) / sqrt(2)) if np.isfinite(z) else np.nan, status="measured")
    else:
        row["status"] = "insufficient"
    return row


def heterogeneity(g, rcol, pcol, rng):
    """섹터 간 흩어짐 순열검정. 통계량 = Σ n_s (log 배수_s − log 배수_전체)², 표본 30건 이상 섹터만."""
    g = g[g[pcol].notna() & (g[pcol] > 0) & g.sector.notna()]
    keep = g.sector.value_counts(); keep = keep[keep >= CELL_MIN].index
    g = g[g.sector.isin(keep)]
    if len(keep) < 2:
        return {"sectors_tested": int(len(keep))}
    r, p, lab = g[rcol].to_numpy(), g[pcol].to_numpy(), pd.Categorical(g.sector).codes
    allrel = np.log(np.median(r) / np.median(p))

    def stat(l):
        s = 0.0
        for k in np.unique(l):
            m = l == k
            s += m.sum() * (np.log(np.median(r[m]) / np.median(p[m])) - allrel) ** 2
        return s
    obs = stat(lab)
    null = np.array([stat(rng.permutation(lab)) for _ in range(PERM)])
    return {"sectors_tested": int(len(keep)), "events_tested": int(len(g)), "stat": obs,
            "null_median": float(np.median(null)), "p_perm": float((1 + (null >= obs).sum()) / (PERM + 1))}


def holm_bh(p):
    p = np.asarray(p, float); m = len(p); o = np.argsort(p)
    holm = np.minimum(1, np.maximum.accumulate((m - np.arange(m)) * p[o]))
    bh = np.minimum(1, np.minimum.accumulate(((m / np.arange(1, m + 1)) * p[o])[::-1])[::-1])
    a, b = np.empty(m), np.empty(m); a[o] = holm; b[o] = bh
    return a, b


def run(ev, horizon):
    rcol, pcol = f"ratio{horizon}", f"placebo{horizon}"
    d = ev[(ev.status == "measured") & ev[rcol].notna() & ev[f"isolated{horizon}"] & ev["size"].notna()].copy()
    d["size_key"] = np.where(d.type.isin(SIZE_TYPES), d["size"], "전체")
    rng = np.random.default_rng(SEED + horizon)
    cells, het = [], []
    sectors = sorted(d.sector.dropna().unique())
    for typ, g in d.groupby("type"):
        dates = pd.Index(g.date.unique())
        W = rng.multinomial(len(dates), np.full(len(dates), 1 / len(dates)), size=BOOT).astype(np.float32)
        cells.append({"type": typ, "sector": None, "size": "전체", "level": "type", **cell_stats(g, dates, W, rcol, pcol)})
        for sk, gs in g.groupby("size_key"):
            if sk != "전체":
                cells.append({"type": typ, "sector": None, "size": sk, "level": "type_size", **cell_stats(gs, dates, W, rcol, pcol)})
            het.append({"type": typ, "size": sk, "horizon": horizon, **heterogeneity(gs, rcol, pcol, rng)})
            for sec, h in gs.groupby("sector"):
                cells.append({"type": typ, "sector": sec, "size": sk, "level": "type_sector" + ("_size" if sk != "전체" else ""),
                              **cell_stats(h, dates, W, rcol, pcol)})
    cells = pd.DataFrame(cells); cells["horizon"] = horizon
    for lvl, idx in cells[cells.p.notna()].groupby("level").groups.items():
        cells.loc[idx, "p_holm"], cells.loc[idx, "p_bh"] = holm_bh(cells.loc[idx, "p"])
    het = pd.DataFrame(het)
    if "p_perm" in het:
        ok = het.p_perm.notna(); het.loc[ok, "p_holm"], het.loc[ok, "p_bh"] = holm_bh(het.loc[ok, "p_perm"])
    # 최종 표: 모든 (유형, 섹터, 규모키) 조합에 가장 구체적인 측정 칸을 붙인다
    meas = cells[cells.status == "measured"].set_index(["level", "type", "sector", "size"], drop=False)
    final = []
    for typ in d.type.unique():
        sizes = ["대형", "중형", "소형"] if typ in SIZE_TYPES else ["전체"]
        for sec in sectors:
            for sk in sizes:
                tries = ([("type_sector_size", sec, sk), ("type_size", None, sk), ("type", None, "전체")] if sk != "전체"
                         else [("type_sector", sec, "전체"), ("type", None, "전체")])
                for lvl, s_, z_ in tries:
                    key = (lvl, typ, s_, z_)
                    if key in meas.index:
                        c = meas.loc[key]
                        final.append({"type": typ, "sector": sec, "size": sk, "horizon": horizon, "basis": lvl,
                                      "n": int(c.n_paired), "relative": c.relative, "ci_low": c.ci_low, "ci_high": c.ci_high,
                                      "p_holm": c.get("p_holm")})
                        break
                else:
                    final.append({"type": typ, "sector": sec, "size": sk, "horizon": horizon, "basis": "unscored"})
    return cells, het, pd.DataFrame(final)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True, help="v1 events.parquet")
    ap.add_argument("--stock-list", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    ev = attach_sector(pd.read_parquet(a.events), Path(a.stock_list))
    names = json.loads((HERE / "sector_names.json").read_text(encoding="utf-8"))
    C, H, F = [], [], []
    for h in (1, 2):
        c, het, f = run(ev, h); C.append(c); H.append(het); F.append(f)
    for nm, df in (("sector_cells", C), ("sector_heterogeneity", H), ("sector_final", F)):
        df = pd.concat(df, ignore_index=True)
        if "sector" in df:
            df.insert(df.columns.get_loc("sector") + 1, "sector_name", df.sector.map(names))
        df.to_csv(out / f"{nm}.csv", index=False, encoding="utf-8-sig")
    meas = ev[ev.status == "measured"]
    man = {"rule_version": RULE_VERSION, "size_types": SIZE_TYPES, "cell_min": CELL_MIN, "cluster_min": CLUSTER_MIN,
           "bootstrap": BOOT, "permutations": PERM, "seed": SEED, "stars": "매기지 않음 (2026-12-08, 마이그레이션 23)",
           "measured_events": int(len(meas)), "events_without_sector": int(meas.sector.isna().sum()),
           "sectors": int(meas.sector.nunique())}
    (out / "sector_manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    print(man)


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# 축소(부분 합동) 추정 — 2026-12-08
# 섹터 칸 값을 유형(×규모) 평균 쪽으로 당긴다. 당기는 정도는 섹터 간 실제 흩어짐(τ²)과 칸의 불확실성(se²)으로 정한다.
#   y_s = log(평소 대비 배수_s),  μ = log(유형(×규모) 배수)
#   τ² = DerSimonian–Laird,  B_s = τ² / (τ² + se_s²),  ŷ_s = μ + B_s (y_s − μ)
#   분산 ≈ B_s se_s² + (1 − B_s)² se_μ²
# 섹터 차이가 없으면 τ²≈0 이라 모든 섹터가 유형 평균이 된다. 표본이 적은 섹터일수록 더 당겨진다.
# 10건 미만 섹터·섹터 모를 때(sector='')는 y_s 를 쓰지 않고 유형 평균을 받되, 구간은 예측 구간이다:
#   분산 = τ² + se_μ²  (그 섹터가 평균에서 얼마나 떨어져 있을지 모르는 만큼 넓힌다. B→0 극한과 같다)
#   2026-12-08 고침: 전에는 se_μ² 만 써서, 표본 없는 섹터의 구간이 표본 있는 섹터보다 좁게 나왔다.
SHRINK_MIN = 10
#: 섹터 순열검정(Holm)에서 섹터 차이가 확인된 유형만 섹터별 값을 둔다 (2026-12-08: 잠정실적 1일 p_holm 0.036).
#: 나머지 유형은 τ²=0 으로 고정해 유형(×규모) 평균을 쓴다. DL τ 는 참고로 groups 파일에 남긴다.
SECTOR_TYPES = ("잠정실적",)


def _log_rel_boot(h, dates, W, rcol, pcol):
    hp = h[h[pcol].notna() & (h[pcol] > 0)]
    if len(hp) < SHRINK_MIN or hp.date.nunique() < 5:
        return None
    y = float(np.log(hp[rcol].median() / hp[pcol].median()))
    gi = dates.get_indexer(hp.date)
    rb = wmedian_boot(hp[rcol].to_numpy(), gi, W); pb = wmedian_boot(hp[pcol].to_numpy(), gi, W)
    with np.errstate(divide="ignore", invalid="ignore"):
        lb = np.log(rb / pb)
    lb = lb[np.isfinite(lb)]
    se = float(np.std(lb, ddof=1))
    return (y, se, len(hp)) if np.isfinite(y) and se > 0 else None


def shrunk_table(ev, horizon, sectors):
    rcol, pcol = f"ratio{horizon}", f"placebo{horizon}"
    d = ev[(ev.status == "measured") & ev[rcol].notna() & ev[f"isolated{horizon}"] & ev["size"].notna()].copy()
    d["size_key"] = np.where(d.type.isin(SIZE_TYPES), d["size"], "전체")
    rng = np.random.default_rng(SEED + 100 + horizon)
    rows, groups = [], []
    for typ, g in d.groupby("type"):
        dates = pd.Index(g.date.unique())
        W = rng.multinomial(len(dates), np.full(len(dates), 1 / len(dates)), size=BOOT).astype(np.float32)
        for sk, gs in g.groupby("size_key"):
            top = _log_rel_boot(gs, dates, W, rcol, pcol)
            if top is None:
                continue
            mu, se_mu, n_grp = top
            est = {sec: _log_rel_boot(h, dates, W, rcol, pcol) for sec, h in gs.groupby("sector")}
            est = {k: v for k, v in est.items() if v is not None}
            ys = np.array([v[0] for v in est.values()]); ses = np.array([v[1] for v in est.values()])
            tau2 = 0.0
            if len(ys) >= 2:
                w = 1 / ses ** 2; yb = (w * ys).sum() / w.sum(); Q = (w * (ys - yb) ** 2).sum()
                tau2 = max(0.0, (Q - (len(ys) - 1)) / (w.sum() - (w ** 2).sum() / w.sum()))
            tau_dl = float(np.sqrt(tau2))
            if typ not in SECTOR_TYPES:
                tau2 = 0.0
            groups.append({"type": typ, "size": sk, "horizon": horizon, "n": n_grp, "relative": np.exp(mu),
                           "se_log": se_mu, "sectors_used": len(ys), "tau_dl": tau_dl, "tau_used": float(np.sqrt(tau2)),
                           "sector_key": typ in SECTOR_TYPES})
            n_by_sec = gs.groupby("sector").size()
            for sec in list(sectors) + [""]:  # "" = 섹터 모를 때
                n_s = int(n_by_sec.get(sec, 0)) if sec else 0
                if sec in est:
                    y, se, _ = est[sec]; B = tau2 / (tau2 + se ** 2) if tau2 > 0 else 0.0
                    yh = mu + B * (y - mu); var = B * se ** 2 + (1 - B) ** 2 * se_mu ** 2; raw = np.exp(y)
                    basis = "sector_shrunk" if B > 0 else "group_mean_tau0"
                else:
                    B, yh, var, raw = 0.0, mu, tau2 + se_mu ** 2, np.nan
                    basis = "unknown_sector" if not sec else "group_mean_predictive"
                lo, hi = np.exp(yh - 1.96 * np.sqrt(var)), np.exp(yh + 1.96 * np.sqrt(var))
                rows.append({"type": typ, "sector": sec, "size": sk, "horizon": horizon, "n_sector": n_s, "n_group": n_grp,
                             "raw_relative": raw, "shrink_weight": B, "relative": float(np.exp(yh)),
                             "ci_low": float(lo), "ci_high": float(hi), "group_relative": float(np.exp(mu)),
                             "basis": basis})
    return pd.DataFrame(rows), pd.DataFrame(groups)


def main_shrink():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True); ap.add_argument("--stock-list", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(); out = Path(a.out)
    ev = attach_sector(pd.read_parquet(a.events), Path(a.stock_list))
    names = json.loads((HERE / "sector_names.json").read_text(encoding="utf-8"))
    sectors = sorted(ev.sector.dropna().unique())
    R, G = [], []
    for h in (1, 2):
        r, g = shrunk_table(ev, h, sectors); R.append(r); G.append(g)
    r = pd.concat(R, ignore_index=True); r.insert(2, "sector_name", r.sector.map(names))
    r.to_csv(out / "sector_shrunk.csv", index=False, encoding="utf-8-sig")
    pd.concat(G, ignore_index=True).to_csv(out / "sector_shrunk_groups.csv", index=False, encoding="utf-8-sig")
    print(len(r))
