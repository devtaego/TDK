# -*- coding: utf-8 -*-
"""장중 판정: 5분봉이 끝날 때마다 키움에서 오늘 5분봉을 받아 새벽 기준과 비교하고, 알림을 Supabase 에 넣는다.

흐름
  1. 시작: Supabase 에서 오늘 이전 가장 최근 기준(air.intraday_baselines)과 기준값 k 를 읽는다
  2. 매 회차 (봉 끝 + lag 초): 대용 ETF(069500) → 종목 순으로 키움 ka10080(5분봉, 수정주가) 한 페이지씩 받는다
  3. 끝난 슬롯마다 z = (ε − center) / scale 을 계산해 |z| ≥ k[규모군][시간대] 면 알림 (하루 종목당 방향별 1회)
     회차가 5분보다 길어지면 다음 회차가 밀린 슬롯을 순서대로 본다 (건너뛰는 슬롯 없음)
  4. 알림은 바로 air.anomaly_signals (signal_scope='intraday') 와 out/intraday/<날짜>/alerts.csv 에 쓴다
  5. 15:30 봉까지 보고 끝낸다. 전 종목·슬롯 z 는 out/intraday/<날짜>/zlog.parquet

판정하지 않는 경우
  - 휴장일·개장 지연일: 09:15 까지 대용 ETF 봉이 없으면 끝낸다 (status no_session)
    늦게 띄워 이미 봉이 있는데 첫 봉이 09:00 이 아니면 (수능일 10:00 개장 등) 끝낸다 (status late_open).
    개장이 늦은 날은 슬롯 라벨이 밀려 기준과 맞지 않는다. 기준 계산에서도 이런 날은 빠진다
  - 09:00 봉이 없는 종목 (시가 없음) → 그 종목은 그날 보류. 기준 계산에서도 이런 날은 빠진다
  - 거래량 미달(하루 10주 이하) 규칙은 장 마감 후에야 알 수 있어 장중에는 적용하지 않는다

사용 (shared/.env 에 KIWOOM_APPKEY / KIWOOM_SECRETKEY, 환경변수 AIR_ANOMALY_DATABASE_URL)
  python realtime_judge.py                           # 장 시작 전에 띄우면 15:35 이후 끝난다
  python realtime_judge.py --dry-run                 # Supabase 에 알림을 쓰지 않는다 (기준은 읽는다)
  python realtime_judge.py --codes 005930,000660     # 일부 종목만
  python realtime_judge.py --asof 15:40 --once --dry-run      # 장 마감 후 점검: 오늘 전체를 한 번에 판정
  python realtime_judge.py --baseline-file out/baselines/baseline_asof_20261204.parquet --dry-run   # Supabase 없이
  python realtime_judge.py --replay 2026-12-04 --baseline-file ... --data-root ...   # 로컬 5분봉으로 하루 재생 (검증)
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import intraday_core as core  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
MARKET_DATA = HERE.parent.parent / "shared" / "market-data"


def now_kst() -> pd.Timestamp:
    return pd.Timestamp(dt.datetime.now(KST).replace(tzinfo=None))


# ---------------------------------------------------------------------------
# 시계 (실제 / 재생)
# ---------------------------------------------------------------------------
class RealClock:
    def now(self) -> pd.Timestamp:
        return now_kst()

    def sleep_until(self, t: pd.Timestamp):
        while True:
            left = (t - self.now()).total_seconds()
            if left <= 0:
                return
            time.sleep(min(left, 30))


class ReplayClock:
    def __init__(self, day):
        self.t = pd.Timestamp(day).normalize() + pd.Timedelta(hours=8, minutes=50)

    def now(self):
        return self.t

    def sleep_until(self, t):
        self.t = max(self.t, t)


# ---------------------------------------------------------------------------
# 5분봉 가져오기 (키움 / 로컬 재생)
# ---------------------------------------------------------------------------
class KiwoomBars:
    """키움 REST ka10080 (5분봉, 수정주가). 첫 페이지에 오늘 봉(최대 약 140개)이 다 들어 있어 한 번만 부른다.

    요청·재시도·인증은 shared/market-data/05_kiwoom_history_duckdb.py 와 같은 함수를 쓴다 (.env 도 거기서 읽는다).
    """

    def __init__(self, delay: float):
        sys.path.insert(0, str(MARKET_DATA))
        self.c05 = importlib.import_module("05_kiwoom_history_duckdb")
        self.delay = delay
        self.n = 0
        self._login()

    def _login(self):
        appkey, secret = os.environ.get("KIWOOM_APPKEY"), os.environ.get("KIWOOM_SECRETKEY")
        if not appkey or not secret:
            raise SystemExit("KIWOOM_APPKEY / KIWOOM_SECRETKEY 가 없습니다 (shared/.env 또는 환경변수). 값은 출력하지 않습니다.")
        self.tok = self.c05.get_token(appkey, secret)

    def _post(self, code, day, cont=None, nxt=None):
        body = {"stk_cd": code, "tic_scope": "5", "upd_stkpc_tp": "1", "base_dt": pd.Timestamp(day).strftime("%Y%m%d")}
        return self.c05.post(self.tok, "ka10080", "/api/dostk/chart", body, cont, nxt)

    def _page(self, code, day, cont=None, nxt=None):
        try:
            return self._post(code, day, cont, nxt)
        except Exception as e:  # 토큰 만료면 한 번 다시 받는다
            msg = str(e)
            if not any(s in msg for s in ("토큰", "Token", "token", "8005", "401")):
                raise
            self._login()
            return self._post(code, day, cont, nxt)
        finally:
            self.n += 1
            time.sleep(self.delay)

    def bars(self, code, day) -> pd.DataFrame:
        day0 = pd.Timestamp(day).normalize().strftime("%Y%m%d")
        rows, cont, nxt = [], None, None
        for _ in range(3):              # 보통 첫 페이지에 오늘 봉이 다 있다. 오늘 09:00 이전 봉이 안 보이면 다음 페이지
            j, cont, nxt = self._page(code, day, cont, nxt)
            lst = self.c05._rows(j)
            rows.extend(lst)
            if not lst or cont != "Y" or min(str(r["cntr_tm"])[:8] for r in lst) < day0:
                break
        if not rows:
            return pd.DataFrame(columns=["ts", "open", "close"])
        df = pd.DataFrame(rows)
        to_num = self.c05.to_num
        out = pd.DataFrame({"ts": pd.to_datetime(df["cntr_tm"].astype(str).str[:14], format="%Y%m%d%H%M%S"),
                            "open": df["open_pric"].map(to_num), "close": df["cur_prc"].map(to_num)})
        return out[out.ts.dt.normalize() == pd.Timestamp(day).normalize()]


class ReplayBars:
    """로컬 5분봉으로 하루를 재생한다. 시계보다 늦게 시작하는 봉은 아직 없는 것으로 본다."""

    def __init__(self, root: Path, day, clock: ReplayClock):
        self.root, self.day, self.clock, self.cache, self.n = Path(root), pd.Timestamp(day).normalize(), clock, {}, 0

    def bars(self, code, day) -> pd.DataFrame:
        self.n += 1
        if code not in self.cache:
            p = self.root / "hist_min5" / "NONE" / f"{code}.parquet"
            m = pd.read_parquet(p, columns=["ts", "open", "close"]) if p.exists() else pd.DataFrame(columns=["ts", "open", "close"])
            m["ts"] = pd.to_datetime(m["ts"])
            self.cache[code] = m[m.ts.dt.normalize() == self.day]
        m = self.cache[code]
        return m[m.ts <= self.clock.now()]


# ---------------------------------------------------------------------------
# 기준 읽기
# ---------------------------------------------------------------------------
def load_from_file(path: Path, thresholds: Path, conn=None):
    df = pd.read_parquet(path)
    th = core.Thresholds.load(thresholds)
    if df.param_version.iloc[0] != th.param_version:
        raise SystemExit(f"기준 파일 param_version({df.param_version.iloc[0]})이 thresholds({th.param_version})와 다릅니다.")
    ids = {}
    if conn is not None:
        import supabase_io
        ids = supabase_io.instrument_ids(conn, df.code.tolist())
    base = {r.code: core.StockBaseline.from_row(r, ids.get(r.code)) for r in df.itertuples(index=False)}
    return pd.Timestamp(df.data_asof.iloc[0]).date(), th, base


# ---------------------------------------------------------------------------
# 판정 루프
# ---------------------------------------------------------------------------
class Session:
    def __init__(self, day, base, th, baseline_asof, fetch, clock, out_dir: Path, conn=None,
                 lag_sec=20.0, asof_hm: str | None = None, log=print):
        self.day = pd.Timestamp(day).normalize()
        self.th, self.asof, self.fetch, self.clock, self.conn = th, baseline_asof, fetch, clock, conn
        self.lag, self.asof_hm, self.log = lag_sec, asof_hm, log
        self.judge = core.DayJudge(self.day, base, th)
        self.codes = sorted(base)
        self.proxies = sorted({b.proxy for b in base.values()})
        self.dir = out_dir / self.day.strftime("%Y%m%d")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.dir / "state.json"
        if self.state_path.exists():
            self.judge.restore(json.loads(self.state_path.read_text(encoding="utf-8")))
        self.alerts_path = self.dir / "alerts.csv"
        self.zlog, self.pending, self.rounds = [], [], []
        self.status = "running"

    # -- 회차 범위 -----------------------------------------------------------
    def cutoff(self) -> int:
        if self.asof_hm:
            t = self.day + pd.Timedelta(hours=int(self.asof_hm[:2]), minutes=int(self.asof_hm[3:5]))
            return core.completed_cutoff(t, self.day, 0)
        return core.completed_cutoff(self.clock.now(), self.day, self.lag)

    # -- 대용 ETF -------------------------------------------------------------
    def proxy_closes(self, cutoff):
        out = {}
        for p in self.proxies:
            bars = self.fetch.bars(p, self.day)
            closes, o = core.slot_closes(bars, self.day)
            if len(bars) == 0:
                if cutoff >= core.SLOT_INDEX["09:15"]:
                    self.status = "no_session"          # 휴장일
                return None
            first = pd.to_datetime(bars.ts).min().strftime("%H:%M")
            if first != "09:00" or not o > 0:
                if first > "09:00" or cutoff >= core.SLOT_INDEX["09:15"]:
                    self.status = "late_open"           # 개장 지연일: 기준과 슬롯이 맞지 않는다
                return None
            out[p] = (closes, o)
        return out

    # -- 한 회차 --------------------------------------------------------------
    def run_round(self, cutoff: int) -> int:
        t0 = time.time()
        px = self.proxy_closes(cutoff)
        if px is None:
            return 0
        n_alert = n_err = 0
        for code in self.codes:
            if code in self.judge.hold or self.judge.done[code] >= cutoff:
                continue
            b = self.judge.base[code]
            try:
                bars = self.fetch.bars(code, self.day)
            except Exception as e:  # 한 종목 실패가 회차를 멈추지 않게 한다. 다음 회차가 밀린 슬롯을 본다
                n_err += 1
                if n_err <= 3:
                    self.log(f"  {code} 받기 실패: {str(e)[:120]}")
                continue
            closes, o = core.slot_closes(bars, self.day)
            pc, po = px[b.proxy]
            alerts, zl = self.judge.evaluate(code, closes, o, pc, po, cutoff)
            self.zlog.extend(zl)
            for a in alerts:
                self.emit(a)
                n_alert += 1
        self.flush_pending()
        self.save()
        sec = time.time() - t0
        self.rounds.append({"cutoff": core.SLOTS[cutoff], "seconds": round(sec, 1), "alerts": n_alert, "errors": n_err,
                            "at": str(self.clock.now())[:19]})
        self.log(f"[{str(self.clock.now())[11:19]}] {core.SLOTS[cutoff]} 봉까지 판정: 알림 {n_alert}, 실패 {n_err}, "
                 f"보류 {len(self.judge.hold)}, {sec:.0f}초")
        return n_alert

    # -- 알림 -----------------------------------------------------------------
    def emit(self, a: dict):
        a = dict(a, day=str(self.day.date()), judged_at=str(self.clock.now())[:19], published="")
        self.log(f"  알림 {a['code']} {a['slot']} {a['direction']} z={a['z']:.2f} (k {a['k']:.2f}, {a['size_group']})")
        if self.conn is not None:
            self.pending.append(a)
        else:
            self.write_alert(a)

    def flush_pending(self):
        if self.conn is None or not self.pending:
            return
        import supabase_io
        left = []
        for a in self.pending:
            try:
                sid = supabase_io.insert_signal(self.conn, a, self.day, self.th.param_version, self.asof)
                a["published"] = sid or "duplicate"
                self.write_alert(a)
            except Exception as e:      # 연결이 끊기면 다음 회차에 다시 넣는다
                a["published"] = f"failed: {str(e)[:80]}"
                left.append(a)
        if left:
            self.log(f"  Supabase 기록 실패 {len(left)}건 → 다음 회차에 다시 시도")
        self.pending = left

    def write_alert(self, a: dict):
        cols = ["day", "slot", "code", "direction", "z", "k", "bucket", "size_group", "excess_return", "stock_return",
                "raw_return", "index_code", "index_return", "beta", "center", "scale", "judged_at", "published"]
        pd.DataFrame([{c: a.get(c) for c in cols}]).to_csv(self.alerts_path, mode="a", index=False,
                                                           header=not self.alerts_path.exists(), encoding="utf-8-sig")

    # -- 저장 -----------------------------------------------------------------
    def save(self):
        st = self.judge.state()
        st["baseline_asof"] = str(self.asof)
        st["param_version"] = self.th.param_version
        tmp = self.state_path.with_name("state.json.tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)
        if self.zlog:
            z = pd.DataFrame(self.zlog, columns=["code", "slot", "z", "excess_return"])
            p = self.dir / "zlog.parquet"
            if p.exists():
                z = pd.concat([pd.read_parquet(p), z], ignore_index=True)
            z.to_parquet(p, index=False)
            self.zlog = []

    def finished(self, cutoff: int) -> bool:
        last = len(core.SLOTS) - 1
        return cutoff >= last and all(self.judge.done[c] >= last or c in self.judge.hold for c in self.codes)

    # -- 메인 루프 ------------------------------------------------------------
    def run(self, once=False, final_retries=3):
        last_round, last = -2, len(core.SLOTS) - 1
        retries = 0
        while True:
            cutoff = self.cutoff()
            if cutoff >= 0 and (cutoff > last_round or (cutoff == last and retries < final_retries)):
                if cutoff == last_round:
                    retries += 1                        # 마지막 봉에서 받기 실패한 종목만 다시 받는다
                self.run_round(cutoff)
                last_round = cutoff
            if self.status != "running" or once or self.finished(cutoff):
                break
            if cutoff == last:
                if retries >= final_retries:
                    break
                self.clock.sleep_until(self.clock.now() + pd.Timedelta(seconds=30))
                continue
            self.clock.sleep_until(core.slot_due_time(self.day, cutoff + 1, self.lag))
        if self.status == "running":
            self.status = "done" if self.finished(self.cutoff()) else "stopped"
        summary = {"day": str(self.day.date()), "status": self.status, "baseline_asof": str(self.asof),
                   "param_version": self.th.param_version, "codes": len(self.codes),
                   "alerts": int(sum(len(f) for f in self.judge.fired.values())), "hold": len(self.judge.hold),
                   "requests": getattr(self.fetch, "n", None), "rounds": self.rounds[-5:],
                   "max_round_seconds": max([r["seconds"] for r in self.rounds], default=0)}
        (self.dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        self.log(json.dumps({k: v for k, v in summary.items() if k != "rounds"}, ensure_ascii=False))
        return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline-file", help="Supabase 대신 nightly_baseline.py 가 만든 parquet 을 쓴다")
    ap.add_argument("--thresholds", default=str(HERE / "prototype" / "thresholds.json"), help="--baseline-file 과 함께")
    ap.add_argument("--codes", help="쉼표로 구분한 종목코드만 판정")
    ap.add_argument("--dry-run", action="store_true", help="알림을 Supabase 에 쓰지 않는다")
    ap.add_argument("--once", action="store_true", help="한 회차만 돌고 끝낸다")
    ap.add_argument("--asof", help="HH:MM. 이 시각까지 끝난 봉을 판정한다 (장 마감 후 점검용)")
    ap.add_argument("--replay", help="YYYY-MM-DD. 로컬 5분봉으로 그날을 재생한다 (키움 안 부름)")
    ap.add_argument("--data-root", help="--replay 용 (기본 AIR_DATA_ROOT)")
    ap.add_argument("--lag", type=float, default=20.0, help="봉이 끝나고 몇 초 뒤에 받을지 (기본 20)")
    ap.add_argument("--delay", type=float, default=float(os.environ.get("KIWOOM_RT_DELAY", "0.2")),
                    help="키움 요청 간격 초 (기본 0.2, 429 가 나면 05 의 재시도가 늦춘다)")
    ap.add_argument("--out-dir", default=str(HERE / "out" / "intraday"))
    a = ap.parse_args(argv)

    day = pd.Timestamp(a.replay).normalize() if a.replay else now_kst().normalize()
    if not a.replay and day.dayofweek >= 5:
        print("주말이라 판정하지 않습니다.")
        return 0

    conn = None
    need_db = not a.dry_run or not a.baseline_file
    if need_db:
        import supabase_io
        conn = supabase_io.connect()
    if a.baseline_file:
        asof, th, base = load_from_file(Path(a.baseline_file), Path(a.thresholds), conn)
    else:
        import supabase_io
        asof, th, base = supabase_io.load_latest_baselines(conn, day)
    gap = (pd.Timestamp(day).date() - asof).days
    if gap <= 0:
        raise SystemExit(f"기준({asof})이 판정일({day.date()})보다 이전이 아닙니다.")
    if gap > 4:
        print(f"경고: 기준이 {gap}일 전({asof}) 것입니다. 새벽 기준 계산이 돌았는지 확인하세요.")
    if a.codes:
        want = {c.strip() for c in a.codes.split(",") if c.strip()}
        base = {c: b for c, b in base.items() if c in want}
    if conn is not None:
        missing = [c for c, b in base.items() if not b.instrument_id]
        if missing:
            print(f"종목 마스터에 없는 {len(missing)}종목은 알림을 Supabase 에 못 넣어 판정에서 뺍니다: {missing[:10]}")
            base = {c: b for c, b in base.items() if b.instrument_id}
    if not base:
        raise SystemExit("판정할 종목이 없습니다.")
    print(f"장중 판정 {day.date()}: {len(base)}종목, 기준 {asof}, {th.param_version}, "
          f"{'Supabase 기록' if (conn is not None and not a.dry_run) else '기록 안 함(dry-run)'}", flush=True)

    if a.replay:
        clock = ReplayClock(day)
        if a.asof:
            clock.t = day + pd.Timedelta(hours=int(a.asof[:2]), minutes=int(a.asof[3:5]))
        root = Path(os.path.expanduser(a.data_root or os.environ.get("AIR_DATA_ROOT", ""))).resolve()
        fetch = ReplayBars(root, day, clock)
    else:
        clock = RealClock()
        fetch = KiwoomBars(a.delay)
    s = Session(day, base, th, asof, fetch, clock, Path(a.out_dir), conn=None if a.dry_run else conn,
                lag_sec=a.lag, asof_hm=a.asof, log=lambda m: print(m, flush=True))
    s.run(once=a.once)
    return 0


if __name__ == "__main__":
    sys.exit(main())
