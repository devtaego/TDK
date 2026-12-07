"""일 1회 종가 판정: 기준일 종가로 알림 후보를 만든다 (분석용 클린 데이터 기준).

- 기준선은 기준일 이전 데이터만 쓴다. 기준일까지 잘라서 판정하므로 과거 날짜를 다시 돌려도 당시 결과와 같다.
- 최소 이력: 기준선 유효 값이 ceil(0.8×N)개 미만이면 판정 보류(hold).
- 발송 장부(out/alert_ledger.csv)로 같은 날 같은 알림의 재발송을 막는다. --commit을 줄 때만 기록한다.

사용:
  python daily_check.py --config config.json                       # 최신 거래일 판정 (장부 미기록)
  python daily_check.py --config config.json --date 2026-12-04
  python daily_check.py --config config.json --date 2026-12-04 --commit
  python daily_check.py --config config.json --verify-eval --sample 40   # 검증 결과와 일치하는지 확인
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from air_anomaly.detect import detect_alerts, min_valid, robust_z_detail
from run_validation import load_universe, prepare


def param_version(cfg: dict, params: tuple) -> str:
    """판정 설정값을 한 문자열로 굳힌다. 신호 행에 같이 적어 두면 나중에 어떤 기준으로
    판정했는지 시세를 다시 읽지 않고도 알 수 있다. config의 param_version이 있으면 그것을 쓴다."""
    if cfg.get("param_version"):
        return str(cfg["param_version"])
    N, k_on, k_off, cd = params
    mm = "-beta250d" if cfg.get("market_model", "adjusted") == "beta" else ""
    return (f"price-exret{mm}-N{N}-kon{k_on:g}-koff{k_off:g}-cd{cd}"
            f"-vol{cfg['vol_min']:g}-jump{cfg['jump']:g}-hist{cfg['min_history_ratio']:g}")


def _f(x) -> float:
    """NaN과 inf를 그대로 통과시키되 numpy 스칼라를 파이썬 float으로 바꾼다."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def judge_day(prep: dict, cfg: dict, params: tuple, day):
    """기준일 하루를 판정한다.

    알림 후보 행에는 판정 근거를 함께 싣는다 (초과수익률, z, 기준선 중앙값·척도,
    임계값, 창 길이, 파라미터 버전). 앱이 시세를 다시 읽지 않고도 알림 이유를 설명할 수 있다.
    """
    N, k_on, k_off, cd = params
    mv = min_valid(N, cfg["min_history_ratio"])
    pv = param_version(cfg, params)
    d = pd.Timestamp(day)
    cands, status = [], []
    for code, p in prep.items():
        hit = np.flatnonzero(p["dates"] == d)
        if len(hit) == 0:
            status.append({"date": str(d.date()), "code": code, "name": p["name"], "status": "no_data"})
            continue
        i = int(hit[0])
        z, med, scale, cnt = robust_z_detail(
            p["eps_j"][: i + 1], p["eps_b"][: i + 1], N, mv)
        up, dn = detect_alerts(z, k_on, k_off, cd)
        zi = _f(z[i])
        evidence = {
            "excess_return": _f(p["eps_j"][i]),
            "raw_return": _f(p["raw_simple"][i]),
            "stock_return": _f(p.get("stock_ret", [np.nan] * (i + 1))[i]),
            "index_code": p.get("index_code"),
            "index_return": _f(p.get("index_ret", [np.nan] * (i + 1))[i]),
            "beta": _f(p.get("beta", [np.nan] * (i + 1))[i]),
            "z_score": zi,
            "baseline_window": N,
            "baseline_median": _f(med[i]),
            "baseline_scale": _f(scale[i]),
            "baseline_count": int(cnt[i]),
            "baseline_min_valid": mv,
            "threshold_on": k_on,
            "threshold_off": k_off,
            "cooldown": cd,
            "param_version": pv,
        }
        if np.isnan(zi):
            state = "hold"
        elif up[i] or dn[i]:
            state = "alert"
        else:
            state = "normal"
        status.append({"date": str(d.date()), "code": code, "name": p["name"],
                       "status": state, **evidence})
        for direction, flag in (("up", up[i]), ("down", dn[i])):
            if flag:
                cands.append({"date": str(d.date()), "code": code, "name": p["name"],
                              "direction": direction, **evidence})
    return pd.DataFrame(cands), pd.DataFrame(status)


def load_ledger(path: Path) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path, dtype={"code": str})
    return pd.DataFrame(columns=["date", "code", "direction", "z"])


def verify_eval(prep: dict, cfg: dict, params: tuple, out: Path, sample: int) -> None:
    ev_dates = sorted({d for p in prep.values() for d in p["dates"][p["ev"]]})
    if sample and sample < len(ev_dates):
        idx = np.linspace(0, len(ev_dates) - 1, sample).round().astype(int)
        ev_dates = [ev_dates[i] for i in sorted(set(idx))]
    daily = set()
    for d in ev_dates:
        c, _ = judge_day(prep, cfg, params, d)
        for r in c.itertuples():
            daily.add((r.date, r.code, r.direction))
    alerts_path = out / "eval_alerts.csv"
    if not alerts_path.exists():
        raise SystemExit(
            f"검증 결과 파일이 없습니다: {alerts_path}\n"
            f"--verify-eval 은 run_validation.py 의 산출물과 대조하는 기능입니다.\n"
            f"먼저 실행하세요:  python run_validation.py --config {Path(__file__).with_name('config.json').name}")
    full = pd.read_csv(alerts_path, dtype={"code": str})
    sampled = {str(d.date()) for d in ev_dates}
    full_set = {(r.date, r.code, r.direction) for r in full.itertuples() if r.date in sampled}
    only_daily = daily - full_set
    only_full = full_set - daily
    print(f"검증 날짜 {len(ev_dates)}일, 일별 판정 알림 {len(daily)}건, 검증 결과 알림 {len(full_set)}건")
    print("일치" if not only_daily and not only_full else "불일치")
    if only_daily:
        print("일별에만 있음:", sorted(only_daily)[:10])
    if only_full:
        print("검증에만 있음:", sorted(only_full)[:10])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--date", default=None)
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--verify-eval", action="store_true")
    ap.add_argument("--sample", type=int, default=0)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    base = cfg_path.parent
    out = base / "out"
    out.mkdir(exist_ok=True)

    P = cfg["params"]
    params = (int(P["N"]), float(P["k_on"]), float(P["k_off"]), int(P["cooldown"]))
    universe, skipped = load_universe(cfg, base)
    prep = prepare(universe, cfg)

    if args.verify_eval:
        verify_eval(prep, cfg, params, out, args.sample)
        return

    day = pd.Timestamp(args.date) if args.date else max(p["dates"].max() for p in prep.values())
    cands, status = judge_day(prep, cfg, params, day)

    ledger_path = out / "alert_ledger.csv"
    ledger = load_ledger(ledger_path)
    sent = set(zip(ledger["date"], ledger["code"], ledger["direction"]))
    if len(cands):
        cands["already_sent"] = [(r.date, r.code, r.direction) in sent for r in cands.itertuples()]
    else:
        cands["already_sent"] = []

    daily_dir = out / "daily"
    daily_dir.mkdir(exist_ok=True)
    tag = str(day.date())
    cands.to_csv(daily_dir / f"{tag}_candidates.csv", index=False, encoding="utf-8-sig")
    status.to_csv(daily_dir / f"{tag}_status.csv", index=False, encoding="utf-8-sig")

    new = cands[~cands["already_sent"]] if len(cands) else cands
    if args.commit and len(new):
        pd.concat([ledger, new[["date", "code", "direction", "z"]]], ignore_index=True).to_csv(
            ledger_path, index=False, encoding="utf-8-sig")

    counts = status["status"].value_counts().to_dict() if len(status) else {}
    print(f"기준일 {tag}: 종목 상태 {counts}")
    if skipped:
        print("제외된 종목:", [s["code"] for s in skipped])
    print(f"알림 후보 {len(cands)}건 (신규 {len(new)}건, 이미 발송 {len(cands) - len(new)}건)"
          + (" -> 장부 기록" if args.commit else " -> 장부 미기록 (--commit 필요)"))
    if len(cands):
        print(cands.to_string(index=False))


if __name__ == "__main__":
    main()
