"""일 1회 종가 판정: 기준일 종가로 알림 후보를 만든다 (분석용 클린 데이터 기준).

- 기준선은 기준일 이전 데이터만 쓴다. 기준일까지 잘라서 판정하므로 과거 날짜를 다시 돌려도 당시 결과와 같다.
- 최소 이력: 기준선 유효 값이 ceil(0.8×N)개 미만이면 판정 보류(hold).
- 발송 장부(out/alert_ledger.csv)로 같은 날 같은 알림의 재발송을 막는다. --commit을 줄 때만 기록한다.
- --publish: 알림 후보를 Supabase air.anomaly_signals (signal_scope='close') 에 넣는다 (publish.py, AIR_ANOMALY_DATABASE_URL).
  같은 종목·날짜·방향·param_version 은 DB unique 키가 막는다. 정상 종목 상태는 로컬에만 둔다.
  판정한 거래일마다 실행 기록(air.anomaly_runs)과 보류 종목(air.anomaly_holds)도 올린다 (마이그레이션 31, 2026-12-10).
  앱은 보류 종목과 실행 기록이 없는 날만 자체 판정으로 대신한다.
- 대상 종목: config 의 universe (기본 코스피 보통주 791개, air_anomaly/universe.py). 약 15초.

사용:
  python daily_check.py --config config.json                       # 최신 거래일 판정 (장부 미기록)
  python daily_check.py --config config.json --date 2026-12-04
  python daily_check.py --config config.json --date 2026-12-04 --commit
  python daily_check.py --config config.json --publish                     # 최신 거래일 판정 → Supabase
                                         # 지난번 올린 날(out/publish_state.json) 다음 거래일부터 최신까지 모두 판정해 올린다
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
    return (f"price-exret-beta250d-N{N}-kon{k_on:g}-koff{k_off:g}-cd{cd}"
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
    ap.add_argument("--publish", action="store_true", help="알림 후보를 Supabase anomaly_signals 에 넣는다")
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

    latest = max(p["dates"].max() for p in prep.values())
    state_path = out / "publish_state.json"
    pv = param_version(cfg, params)
    if args.date:
        days = [pd.Timestamp(args.date)]
    elif args.publish and state_path.exists() and json.loads(state_path.read_text(encoding="utf-8")).get("param_version") == pv:
        # 지난번 올린 날 다음부터 최신 거래일까지 (하루 빠뜨려도 다음 실행이 메운다)
        last = pd.Timestamp(json.loads(state_path.read_text(encoding="utf-8"))["last_day"])
        all_days = sorted({d for p in prep.values() for d in p["dates"] if last < d <= latest})
        days = all_days or [latest]
    else:
        days = [latest]

    conn = None
    if args.publish:
        import publish
        conn = publish.connect()
    try:
        for day in days:
            run_day(day, prep, cfg, params, out, args, skipped, conn)
            if conn is not None and not args.date:
                state_path.write_text(json.dumps({"param_version": pv, "last_day": str(pd.Timestamp(day).date())}),
                                      encoding="utf-8")
    finally:
        if conn is not None:
            conn.close()


def run_day(day, prep, cfg, params, out, args, skipped, conn):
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
    tag = str(pd.Timestamp(day).date())
    cands.to_csv(daily_dir / f"{tag}_candidates.csv", index=False, encoding="utf-8-sig")
    status.to_csv(daily_dir / f"{tag}_status.csv", index=False, encoding="utf-8-sig")

    new = cands[~cands["already_sent"]] if len(cands) else cands
    if args.commit and len(new):
        add = new[["date", "code", "direction", "z_score"]].rename(columns={"z_score": "z"})
        (pd.concat([ledger, add], ignore_index=True) if len(ledger) else add).to_csv(
            ledger_path, index=False, encoding="utf-8-sig")

    published = None
    if conn is not None:
        import publish
        published = publish.publish_candidates(conn, cands)
        try:  # 마이그레이션 31 전이면 표가 없다. 알림 후보는 이미 올렸으니 판정 작업 전체를 실패시키지 않는다
            published["run"] = publish.publish_run(conn, day, status, param_version(cfg, params))
        except Exception as e:  # noqa: BLE001  (psycopg UndefinedTable 등. 연결 문자열은 출력하지 않는다)
            published["run"] = f"실행 기록·보류 종목을 올리지 못함 ({type(e).__name__}). 마이그레이션 31 적용 여부 확인"

    counts = status["status"].value_counts().to_dict() if len(status) else {}
    print(f"기준일 {tag}: 종목 상태 {counts}")
    if skipped:
        print("제외된 종목:", [s["code"] for s in skipped])
    print(f"알림 후보 {len(cands)}건 (신규 {len(new)}건, 이미 발송 {len(cands) - len(new)}건)"
          + (" -> 장부 기록" if args.commit else " -> 장부 미기록 (--commit 필요)"))
    if published is not None:
        print("Supabase:", published)
    if len(cands):
        print(cands[["date", "code", "name", "direction", "z_score", "excess_return", "beta"]].to_string(index=False))

if __name__ == "__main__":
    main()
