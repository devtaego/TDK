"""검증 실행 (분석용 클린 데이터 기준). 대상 종목은 config 의 universe (기본 코스피 보통주, air_anomaly/universe.py).

1) 선택 구간에서 (N, k_on, k_off, cooldown) 격자를 돌려 조건에 맞는 조합을 고른다.
2) 고른 조합 하나만 평가 구간에 적용한다.
3) 한투식 고정 임계(±5%)와 무작위 날짜 대조군과 비교한다.

사용: python run_validation.py --config config.json
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from air_anomaly.detect import detect_alerts, load_close, min_valid, robust_z_masked
from air_anomaly.panel import Panel, hysteresis_matrix
from air_anomaly.series import build_series
from air_anomaly.universe import stock_list

FLAG_COLS = ["etf_etn", "spac", "fund", "low_vol_stock"]
CLOSE_COL, VOLUME_COL = "close_regular", "volume_regular"  # 정규장 기준 (10_build_clean_daily.py)


def load_betas(cfg: dict, base: Path, codes: list[str]) -> dict:
    """시장모형 β (shared/market-data/13_build_beta.py 산출물). 종목코드 → 날짜별 β, '_index' → 종목별 추정 지수."""
    path = resolve_path(cfg["beta_path"], base)
    if not path.exists():
        raise SystemExit(f"β 파일이 없습니다: {path}\nshared/market-data/13_build_beta.py 를 먼저 돌리세요.")
    b = pd.read_parquet(path, columns=["code", "date", "beta", "index_code"], filters=[("code", "in", codes)])
    b["date"] = pd.to_datetime(b["date"])
    return {c: g.set_index("date")["beta"].astype(float) for c, g in b.groupby("code")} | {
        "_index": b.groupby("code")["index_code"].first().to_dict()}


def period_mask(dates, period) -> np.ndarray:
    start, end = pd.Timestamp(period[0]), pd.Timestamp(period[1])
    return np.asarray((dates >= start) & (dates <= end))


def months_between(period) -> float:
    start, end = pd.Timestamp(period[0]), pd.Timestamp(period[1])
    return (end - start).days / 30.44


TRADING_DAYS_PER_MONTH = 21


def active_months(z: np.ndarray, mask: np.ndarray) -> float:
    """구간 안에서 판정할 수 있었던(z 가 있는) 거래일 수 / 21. 종목별 '월 알림 수'의 분모.

    2026-12-08 전에는 구간 달력 길이(선택 36개월)를 모든 종목에 썼다. 파일럿 10종목은 이력이 길어 차이가 작았지만,
    코스피 보통주 대부분은 β 가 2022-06 부터라 선택 구간 앞 9개월을 판정할 수 없다. 달력 길이로 나누면 월 알림 수가
    약 25% 작게 잡힌다 (k_on 3.5 중앙값 0.44 → 판정 가능 기간 기준 0.56).
    """
    return float((~np.isnan(z) & mask).sum()) / TRADING_DAYS_PER_MONTH


def zscores(p: dict, N: int, cfg: dict) -> np.ndarray:
    return robust_z_masked(p["eps_j"], p["eps_b"], N, min_valid(N, cfg["min_history_ratio"]))


def resolve_path(value: str, base: Path) -> Path:
    """설정값의 경로를 푼다.

    - `${AIR_DATA_ROOT}` 같은 환경변수를 먼저 펼친다. 값이 비어 있으면 그대로 둔다.
    - `~`를 홈 폴더로 바꾼다.
    - 그래도 상대경로면 설정 파일이 있는 폴더 기준으로 푼다.

    저장소에는 절대경로를 적지 않는다. 받는 사람은 AIR_DATA_ROOT 하나만 자기 환경에 맞추면 된다.
    """
    expanded = os.path.expanduser(os.path.expandvars(str(value)))
    if "$" in expanded:
        raise SystemExit(
            f"경로에 펼쳐지지 않은 환경변수가 있습니다: {value}\n"
            f"AIR_DATA_ROOT를 설정하세요. 예) analysis-data/parquet/prices")
    path = Path(expanded)
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def load_universe(cfg: dict, base: Path):
    data = resolve_path(cfg["data_dir"], base)
    clean_path = resolve_path(cfg["clean_path"], base)
    # 종가 기준 = KRX 정규장 종가 (15:30). 지수 일봉도 정규장 종가라 시각이 맞는다.
    # 일봉 close는 2026-09-14 애프터마켓 시행 후 20:00 가격이라 쓰지 않는다.
    # close_regular가 NaN인 날(5분봉 없음)은 수익률이 NaN → 판정 보류.
    try:
        clean = pd.read_parquet(clean_path, columns=["code", "date", CLOSE_COL, VOLUME_COL] + FLAG_COLS)
    except Exception as e:
        raise SystemExit(
            f"클린 파일에 {CLOSE_COL}/{VOLUME_COL} 컬럼이 없습니다: {clean_path}\n"
            f"shared/market-data/10_build_clean_daily.py 를 다시 돌려 정규장 종가를 넣으세요. ({e})")
    clean = clean.rename(columns={CLOSE_COL: "close", VOLUME_COL: "volume"})
    clean["date"] = pd.to_datetime(clean["date"])
    stocks = stock_list(cfg, data)
    codes = [st["code"] for st in stocks]
    clean = clean[clean["code"].isin(codes)]
    by_code = dict(tuple(clean.groupby("code", sort=False)))
    index_cache: dict[str, pd.Series] = {}
    betas = load_betas(cfg, base, codes)
    universe, skipped = {}, []
    for st in stocks:
        code = st["code"]
        c = by_code.get(code, clean.iloc[:0])
        c = c.sort_values("date").drop_duplicates("date", keep="last").set_index("date")
        if c.empty:
            skipped.append({"code": code, "name": st["name"], "reason": "데이터 없음"})
            continue
        flagged = [f for f in FLAG_COLS if c[f].any()]
        if flagged:
            skipped.append({"code": code, "name": st["name"], "reason": "제외 플래그: " + ",".join(flagged)})
            continue
        idx = st["index"]
        if idx not in index_cache:
            index_cache[idx] = load_close(data / "index_daily" / f"{idx}.parquet")
        if code not in betas:
            skipped.append({"code": code, "name": st["name"], "reason": "β 없음"})
            continue
        if betas["_index"].get(code) != idx:
            raise SystemExit(f"{code}: config 지수 {idx}와 β 추정 지수 {betas['_index'].get(code)}가 다릅니다")
        beta = betas[code]
        series = build_series(c["close"], c["volume"], index_cache[idx], beta,
                              vol_min=cfg["vol_min"], jump=cfg["jump"], win=cfg["after_jump_window"])
        universe[code] = {"name": st["name"], "series": series, "index_code": idx}
    return universe, skipped


def prepare(universe: dict, cfg: dict) -> dict:
    prep = {}
    for code, item in universe.items():
        ser = item["series"]
        eps_j = ser["eps_j"].to_numpy(dtype=float)
        nxt = np.full(len(eps_j), np.nan)
        nxt[:-1] = np.abs(eps_j[1:])  # 다음 거래일 |초과수익률|: 평가에만 쓴다
        prep[code] = {
            "name": item["name"],
            "dates": ser.index,
            "eps_j": eps_j,
            "eps_b": ser["eps_b"].to_numpy(dtype=float),
            "raw_simple": ser["raw_simple"].to_numpy(dtype=float),
            "stock_ret": (ser["stock_ret"].to_numpy(dtype=float)
                          if "stock_ret" in ser else np.full(len(eps_j), np.nan)),
            "index_ret": (ser["index_ret"].to_numpy(dtype=float)
                          if "index_ret" in ser else np.full(len(eps_j), np.nan)),
            "index_code": item.get("index_code"),
            "beta": (ser["beta"].to_numpy(dtype=float) if "beta" in ser else np.ones(len(eps_j))),
            "nxt": nxt,
            "sel": period_mask(ser.index, cfg["selection"]),
            "ev": period_mask(ser.index, cfg["evaluation"]),
        }
    return prep


def period_stats(up, dn, p, mask, months) -> dict:
    nxt = p["nxt"]
    next_in = np.zeros_like(mask)
    next_in[:-1] = mask[1:]
    ok = mask & next_in & ~np.isnan(nxt)
    alert_days = (up | dn) & ok
    n_alerts = int((up & mask).sum() + (dn & mask).sum())
    return {
        "alerts": n_alerts,
        "per_month": n_alerts / months if months > 0 else np.nan,   # months = active_months (판정 가능 기간)
        "lift_sum": float(nxt[alert_days].sum()),
        "lift_n": int(alert_days.sum()),
        "base_sum": float(nxt[ok].sum()),
        "base_n": int(ok.sum()),
    }


def pooled_lift(stats: list[dict]) -> float:
    ls = sum(s["lift_sum"] for s in stats)
    ln = sum(s["lift_n"] for s in stats)
    bs = sum(s["base_sum"] for s in stats)
    bn = sum(s["base_n"] for s in stats)
    if ln == 0 or bn == 0:
        return float("nan")
    return (ls / ln) / (bs / bn)


def grid_combos(g: dict) -> list[tuple]:
    return [(N, a, b, cd) for N in g["N"] for a in g["k_on"] for b in g["k_off"] if b < a for cd in g["cooldown"]]


def run_grid(prep: dict, cfg: dict) -> pd.DataFrame:
    """선택 구간 격자 탐색. 날짜 × 종목 행렬로 한꺼번에 계산한다 (air_anomaly/panel.py).
    결과는 종목별 루프판(run_grid_reference)과 같다."""
    g = cfg["grid"]
    panel = Panel(prep, "sel")
    rows = []
    for N in g["N"]:
        zs = {code: zscores(p, N, cfg) for code, p in prep.items()}
        months = np.array([active_months(zs[c], prep[c]["sel"]) for c in panel.codes])
        Z = panel.place(zs)
        for N_, k_on, k_off, cd in grid_combos(g):
            if N_ != N:
                continue
            up, dn = hysteresis_matrix(Z, panel.pos, k_on, k_off, cd)
            rows.append({"N": N, "k_on": k_on, "k_off": k_off, "cooldown": cd, **panel.stats(up, dn, months)})
    return pd.DataFrame(rows)


def run_grid_reference(prep: dict, cfg: dict) -> pd.DataFrame:
    """종목별 루프판 (파일럿 시절 원래 코드). 행렬판 대조용으로만 남긴다."""
    g = cfg["grid"]
    combos = [
        (N, a, b, cd)
        for N in g["N"]
        for a in g["k_on"]
        for b in g["k_off"]
        if b < a
        for cd in g["cooldown"]
    ]
    z_by_n = {N: {code: zscores(p, N, cfg) for code, p in prep.items()} for N in g["N"]}
    rows = []
    for N, k_on, k_off, cd in combos:
        stats = []
        for code, p in prep.items():
            up, dn = detect_alerts(z_by_n[N][code], k_on, k_off, cd)
            stats.append(period_stats(up, dn, p, p["sel"], active_months(z_by_n[N][code], p["sel"])))
        counts = [s["per_month"] for s in stats]
        rows.append({
            "N": N, "k_on": k_on, "k_off": k_off, "cooldown": cd,
            "median_monthly": float(np.nanmedian(counts)),
            "max_monthly": float(np.nanmax(counts)),
            "pooled_lift": pooled_lift(stats),
            "total_alerts": sum(s["alerts"] for s in stats),
        })
    return pd.DataFrame(rows)


def choose_params(grid: pd.DataFrame, rule: dict) -> pd.Series:
    lo, hi = rule["median_monthly_alerts_min"], rule["median_monthly_alerts_max"]
    cand = grid[(grid["median_monthly"] >= lo) & (grid["median_monthly"] <= hi)]
    if cand.empty:
        mid = (lo + hi) / 2
        cand = grid.assign(_d=(grid["median_monthly"] - mid).abs()).nsmallest(5, "_d")
    # 동률(선택 구간 알림이 같은 조합)이면 k_off가 큰 쪽. 더 까다로운 재무장 조건이 필요하다는 근거가 데이터에 없다.
    ranked = cand.sort_values(["pooled_lift", "total_alerts", "k_off"], ascending=[False, True, False], na_position="last")
    return ranked.iloc[0]


def evaluate(prep: dict, params: pd.Series, cfg: dict):
    N = int(params["N"])
    k_on, k_off, cd = float(params["k_on"]), float(params["k_off"]), int(params["cooldown"])
    thr = cfg["hantu_threshold"]
    per_stock, alert_rows = [], []
    our_stats, hantu_stats, observed = [], [], {}
    for code, p in prep.items():
        z = zscores(p, N, cfg)
        months = active_months(z, p["ev"])
        up, dn = detect_alerts(z, k_on, k_off, cd)
        s = period_stats(up, dn, p, p["ev"], months)
        h = period_stats(p["raw_simple"] >= thr, p["raw_simple"] <= -thr, p, p["ev"], months)
        our_stats.append(s)
        hantu_stats.append(h)
        observed[code] = s["alerts"]
        per_stock.append({
            "code": code, "name": p["name"],
            "ours_alerts": s["alerts"], "ours_monthly": s["per_month"],
            "hantu_alerts": h["alerts"], "hantu_monthly": h["per_month"],
        })
        for direction, flag in (("up", up), ("down", dn)):
            for i in np.flatnonzero(flag & p["ev"]):
                alert_rows.append({
                    "code": code, "name": p["name"], "date": p["dates"][i].date(),
                    "direction": direction, "z": float(z[i]), "eps": float(p["eps_j"][i]),
                    "raw_simple": float(p["raw_simple"][i]),
                })
    summary = {
        "ours_median_monthly": float(np.nanmedian([s["per_month"] for s in our_stats])),
        "hantu_median_monthly": float(np.nanmedian([s["per_month"] for s in hantu_stats])),
        "ours_pooled_lift": pooled_lift(our_stats),
        "hantu_pooled_lift": pooled_lift(hantu_stats),
        "ours_alerts": sum(s["alerts"] for s in our_stats),
        "hantu_alerts": sum(s["alerts"] for s in hantu_stats),
    }
    return pd.DataFrame(per_stock), pd.DataFrame(alert_rows), summary, observed


def placebo(prep: dict, cfg: dict, observed: dict, observed_lift: float) -> dict:
    """평가 구간 안에서 종목별로 같은 개수의 무작위 날짜를 골라 같은 지표를 계산한다."""
    rng = np.random.default_rng(cfg["seed"])
    pools = []
    for code, p in prep.items():
        mask = p["ev"]
        next_in = np.zeros_like(mask)
        next_in[:-1] = mask[1:]
        ok = mask & next_in & ~np.isnan(p["nxt"])
        pools.append((np.flatnonzero(ok), p["nxt"], observed[code]))
    base_sum = sum(nxt[idx].sum() for idx, nxt, _ in pools)
    base_n = sum(len(idx) for idx, _, _ in pools)
    lifts = []
    for _ in range(cfg["placebo_draws"]):
        s_sum, n_sum = 0.0, 0
        for idx, nxt, k in pools:
            if k > 0 and len(idx) > 0:
                pick = rng.choice(idx, size=min(k, len(idx)), replace=False)
                s_sum += nxt[pick].sum()
                n_sum += len(pick)
        if n_sum and base_n:
            lifts.append((s_sum / n_sum) / (base_sum / base_n))
    lifts = np.array(lifts)
    have = len(lifts) > 0 and not np.isnan(observed_lift)
    return {
        "draws": int(len(lifts)),
        "p5": float(np.percentile(lifts, 5)) if len(lifts) else float("nan"),
        "p50": float(np.percentile(lifts, 50)) if len(lifts) else float("nan"),
        "p95": float(np.percentile(lifts, 95)) if len(lifts) else float("nan"),
        "p_value_ge_observed": float(np.mean(lifts >= observed_lift)) if have else float("nan"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    args = ap.parse_args()
    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    base = cfg_path.parent
    out = base / "out"
    out.mkdir(exist_ok=True)

    universe, skipped = load_universe(cfg, base)
    prep = prepare(universe, cfg)

    grid = run_grid(prep, cfg).sort_values(["pooled_lift", "total_alerts"], ascending=[False, True])
    grid.to_csv(out / "grid_selection.csv", index=False, encoding="utf-8-sig")

    chosen = choose_params(grid, cfg["selection_rule"])
    per_stock, alerts, summary, observed = evaluate(prep, chosen, cfg)
    plc = placebo(prep, cfg, observed, summary["ours_pooled_lift"])

    per_stock.to_csv(out / "eval_per_stock.csv", index=False, encoding="utf-8-sig")
    alerts.to_csv(out / "eval_alerts.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(skipped).to_csv(out / "skipped_stocks.csv", index=False, encoding="utf-8-sig")
    report = {
        "data": "clean (분석용_데이터_규칙)",
        "chosen": {k: chosen[k] for k in ["N", "k_on", "k_off", "cooldown"]},
        "selection_metrics": {k: float(chosen[k]) for k in ["median_monthly", "max_monthly", "pooled_lift", "total_alerts"]},
        "evaluation": summary,
        "placebo": plc,
        "skipped": skipped,
    }
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=lambda o: float(o)), encoding="utf-8"
    )

    print("선택 구간 격자:", len(grid), "조합")
    print("제외된 종목:", skipped if skipped else "없음")
    print("선택된 파라미터:", report["chosen"])
    print("선택 구간 지표:", report["selection_metrics"])
    print("평가 구간 요약:", summary)
    print("무작위 대조군:", plc)
    print(per_stock.to_string(index=False))


if __name__ == "__main__":
    main()
