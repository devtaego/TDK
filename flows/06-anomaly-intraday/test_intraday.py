# -*- coding: utf-8 -*-
"""흐름 6 운영판 단위 테스트 (네트워크·DB 없이). python test_intraday.py

합성 데이터로
  - 새벽 기준 + 장중 z 가 검증판 build_z 와 같은 값을 내는지 (개장 지연일·점프일 제외 포함)
  - 하루 종목당 방향별 1회, 늦은 회차의 밀린 슬롯, 09:00 봉 없는 종목 보류
  - 재생 세션 전체 (휴장일·개장 지연일 포함), Supabase 쓰기 재시도
  - Supabase 행 ↔ Thresholds 왕복, param_version 고정
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import intraday_core as core  # noqa: E402
import nightly_baseline as nb  # noqa: E402
import realtime_judge as rj  # noqa: E402
import supabase_io as sio  # noqa: E402

CODE, PROXY = "111110", "069500"


def load_build_z():
    spec = importlib.util.spec_from_file_location("build_z", HERE / "prototype" / "build_z.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def low_k_thresholds(k=1.0) -> core.Thresholds:
    real = json.loads((HERE / "prototype" / "thresholds.json").read_text(encoding="utf-8"))
    flat = {n: k for n in real["buckets"]}
    return core.Thresholds.from_dict({**real, "k_by_size_group": {g: dict(flat) for g in core.GROUPS},
                                      "k_all": dict(flat)})


def make_root(tmp: Path, n_days=190, seed=7, late_day=150, jump_day=100, holiday_last=False):
    """합성 AIR_DATA_ROOT. 종목 1개 + 대용 ETF 2개 + 지수 일봉 + β + 유니버스 CSV."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2025-03-03", periods=n_days)
    (tmp / "hist_min5" / "NONE").mkdir(parents=True)
    (tmp / "index_daily").mkdir()

    def series(vol, drift_from=None, beta=0.0):
        rows, p = [], 10000.0
        for di, d in enumerate(days):
            o = p * np.exp(rng.normal(0, vol))
            path = o * np.exp(np.cumsum(rng.normal(0, vol / 4, len(core.SLOTS))))
            if drift_from is not None:
                path = path * np.exp(beta * drift_from[di])
            if di == jump_day and drift_from is not None:
                path = path * 1.4                        # 30% 넘는 점프 → 그날과 뒤 5일 기준에서 제외
            for j, s in enumerate(core.SLOTS):
                if di == late_day and s < "10:00":
                    continue                             # 개장 지연일
                ts = d + pd.Timedelta(hours=int(s[:2]), minutes=int(s[3:]))
                rows.append((ts, o if j == 0 else path[j - 1], path[j], 1000 + j))
            p = path[-1]
        return pd.DataFrame(rows, columns=["ts", "open", "close", "volume"])

    px = series(0.01)
    pc, po, _ = core.day_matrix(px)
    lo_p, _ = core.legs(pc, po)
    st = series(0.02, drift_from=lo_p.fillna(0).to_numpy(), beta=0.6)
    if holiday_last:
        px = px[px.ts.dt.normalize() != days[-1]]
    px.to_parquet(tmp / "hist_min5" / "NONE" / f"{PROXY}.parquet")
    px.to_parquet(tmp / "hist_min5" / "NONE" / "229200.parquet")
    st.to_parquet(tmp / "hist_min5" / "NONE" / f"{CODE}.parquet")
    idx = pd.DataFrame({"date": days, "close": 2500 * np.exp(np.cumsum(rng.normal(0, 0.01, n_days)))})
    idx.to_parquet(tmp / "index_daily" / "001.parquet")
    idx.to_parquet(tmp / "index_daily" / "101.parquet")
    pd.DataFrame({"code": CODE, "date": days, "beta": 0.6 + rng.normal(0, 0.02, n_days),
                  "index_code": "001"}).to_parquet(tmp / "beta_daily.parquet")
    pd.DataFrame([{"code": CODE, "name": "합성", "market_code": "0", "etf_etn": "False", "spac": "False",
                   "fund_other": "False", "excluded_default": "False"}]).to_csv(
        tmp / "stock_universe_flags.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame([{"code": CODE, "upSizeName": "중형주"}]).to_csv(
        tmp / "stock_list_full_kiwoom.csv", index=False, encoding="utf-8-sig")
    return days


class Equivalence(unittest.TestCase):
    """운영판 = 검증판 (합성 데이터). 실데이터 대조는 check_equivalence.py."""

    def test_nightly_plus_intraday_matches_build_z(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root)
            bz = load_build_z()
            beta_tbl = pd.read_parquet(root / "beta_daily.parquet")
            idx = {k: np.log(pd.read_parquet(root / "index_daily" / f"{k}.parquet").set_index("date").close).diff()
                   for k in ("001", "101")}
            px = {p: bz.load(str(root), p)[:2] for p in (PROXY, "229200")}
            late = px[PROXY][0].index[px[PROXY][0]["09:00"].isna()]
            self.assertEqual(len(late), 1)
            zdir = root / "z"
            zdir.mkdir()
            self.assertGreater(bz.run(str(root), CODE, beta_tbl, idx, px, late, str(zdir)), 0)
            Z = pd.read_parquet(zdir / f"{CODE}.parquet")
            th = core.Thresholds.load(HERE / "prototype" / "thresholds.json")
            checked = 0
            for d in days[-3:]:
                asof = days[days < d].max()
                df, summ = nb.build(root, th, asof, [CODE], progress=False)
                self.assertEqual(summ["beta_source"], f"beta_daily:{d.date()}")
                r = next(df.itertuples(index=False))
                b = core.StockBaseline.from_row(r)
                closes, o = core.slot_closes(nb.read_min5(root, CODE, d), d)
                pc, po = core.slot_closes(nb.read_min5(root, PROXY, d), d)
                z, eps, _, _ = core.intraday_z(closes, o, pc, po, b.beta, b.center, b.scale)
                row = Z[Z.day == d]
                num = row[["n_" + s for s in core.SLOTS]].to_numpy(float)[0]
                sc = row[["s_" + s for s in core.SLOTS]].to_numpy(float)[0]
                np.testing.assert_allclose(eps - b.center, num, atol=1e-6)
                np.testing.assert_allclose(b.scale, sc, rtol=1e-5)
                np.testing.assert_allclose(z, num / sc, rtol=1e-4, atol=1e-4)
                checked += 1
            self.assertEqual(checked, 3)

    def test_next_day_uses_beta_next(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root)
            th = core.Thresholds.load(HERE / "prototype" / "thresholds.json")
            with self.assertRaises(SystemExit):              # beta_next 가 없으면 멈춘다
                nb.build(root, th, days[-1], [CODE], progress=False)
            pd.DataFrame({"code": [CODE], "asof_date": [days[-2]], "beta": [0.7], "index_code": ["001"]}).to_parquet(
                root / "beta_next.parquet")
            with self.assertRaises(SystemExit):              # 기준일이 다르면 멈춘다
                nb.build(root, th, days[-1], [CODE], progress=False)
            pd.DataFrame({"code": [CODE], "asof_date": [days[-1]], "beta": [0.7], "index_code": ["001"]}).to_parquet(
                root / "beta_next.parquet")
            df, summ = nb.build(root, th, None, [CODE], progress=False)
            self.assertEqual(summ["data_asof"], str(days[-1].date()))
            self.assertAlmostEqual(df.beta.iloc[0], 0.7)
            self.assertEqual(df.size_group.iloc[0], "중형주")
            self.assertEqual(len(df.center.iloc[0]), 77)


def flat_baseline(code="A", group="대형주", center=0.0, scale=0.01, beta=0.5, iid="uuid-a"):
    return core.StockBaseline(code=code, size_group=group, proxy=PROXY, beta=beta,
                              center=np.full(77, center), scale=np.full(77, scale), instrument_id=iid, n_window=118)


class Judge(unittest.TestCase):
    def setUp(self):
        self.th = core.Thresholds.load(HERE / "prototype" / "thresholds.json")
        self.day = pd.Timestamp("2026-12-07")
        self.flat = np.full(77, 100.0)

    def test_once_per_direction_and_catch_up(self):
        j = core.DayJudge(self.day, {"A": flat_baseline()}, self.th)
        closes = self.flat.copy()
        closes[core.SLOT_INDEX["10:40"]:] = 100 * np.exp(0.06)    # z = 6 > k(10:35-11:20 대형) 4.99
        closes[core.SLOT_INDEX["13:30"]:] = 100 * np.exp(-0.05)   # z = −5 > 3.99 (13:15-15:30)
        a1, log1 = j.evaluate("A", closes, 100.0, self.flat, 100.0, core.SLOT_INDEX["10:00"])
        self.assertEqual(a1, [])
        self.assertEqual(len(log1), core.SLOT_INDEX["10:00"] + 1)
        a2, _ = j.evaluate("A", closes, 100.0, self.flat, 100.0, len(core.SLOTS) - 1)   # 밀린 슬롯 한꺼번에
        self.assertEqual([(a["slot"], a["direction"]) for a in a2], [("10:40", "up"), ("13:30", "down")])
        self.assertAlmostEqual(a2[0]["z"], 6.0, places=6)
        self.assertEqual(a2[0]["bucket"], "10:35-11:20")
        self.assertAlmostEqual(a2[0]["k"], 4.993)
        a3, log3 = j.evaluate("A", closes, 100.0, self.flat, 100.0, len(core.SLOTS) - 1)
        self.assertEqual((a3, log3), ([], []))                    # 같은 슬롯은 다시 보지 않는다

    def test_beta_removes_market_move(self):
        j = core.DayJudge(self.day, {"A": flat_baseline(beta=0.5)}, self.th)
        proxy = self.flat * np.exp(0.10)                            # 대용 ETF +10%
        closes = self.flat * np.exp(0.05)                           # 종목 +5% = β·지수 → ε = 0
        a, log = j.evaluate("A", closes, 100.0, proxy, 100.0, 76)
        self.assertEqual(a, [])
        self.assertTrue(np.allclose([z for _, _, z, _ in log], 0))

    def test_small_cap_needs_larger_move(self):
        closes = self.flat.copy()
        closes[core.SLOT_INDEX["09:00"]:] = 100 * np.exp(0.10)      # 09:00 z = 10
        big = core.DayJudge(self.day, {"A": flat_baseline(group="대형주")}, self.th)
        small = core.DayJudge(self.day, {"A": flat_baseline(group="소형주")}, self.th)
        self.assertEqual(big.evaluate("A", closes, 100.0, self.flat, 100.0, 0)[0][0]["slot"], "09:00")  # k 8.02
        self.assertEqual(small.evaluate("A", closes, 100.0, self.flat, 100.0, 0)[0], [])                # k 14.77

    def test_no_open_bar_holds_and_nan_scale_skips(self):
        b = flat_baseline()
        b.scale[5] = np.nan
        j = core.DayJudge(self.day, {"A": b, "B": flat_baseline("B")}, self.th)
        self.assertEqual(j.evaluate("A", self.flat, np.nan, self.flat, 100.0, 3), ([], []))
        self.assertEqual(j.hold, {"A": "no_open_bar"})
        closes = self.flat.copy()
        closes[5] = 200
        j2 = core.DayJudge(self.day, {"A": b}, self.th)
        a, log = j2.evaluate("A", closes, 100.0, self.flat, 100.0, 5)
        self.assertEqual(a, [])
        self.assertTrue(np.isnan(log[5][2]))

    def test_state_roundtrip(self):
        j = core.DayJudge(self.day, {"A": flat_baseline()}, self.th)
        closes = self.flat * np.exp(0.2)
        j.evaluate("A", closes, 100.0, self.flat, 100.0, 10)
        j2 = core.DayJudge(self.day, {"A": flat_baseline()}, self.th)
        j2.restore(json.loads(json.dumps(j.state())))
        self.assertEqual(j2.done, {"A": 10})
        self.assertEqual(j2.fired, {"A": {1: "09:00"}})
        other = core.DayJudge(self.day + pd.Timedelta(days=1), {"A": flat_baseline()}, self.th)
        other.restore(j.state())                                   # 다른 날 상태는 무시
        self.assertEqual(other.done, {"A": -1})

    def test_cutoff_clock(self):
        d = self.day
        self.assertEqual(core.completed_cutoff(d + pd.Timedelta(hours=9, minutes=5, seconds=19), d, 20), -1)
        self.assertEqual(core.completed_cutoff(d + pd.Timedelta(hours=9, minutes=5, seconds=20), d, 20), 0)
        self.assertEqual(core.completed_cutoff(d + pd.Timedelta(hours=15, minutes=30), d, 20), core.SLOT_INDEX["15:15"])
        self.assertEqual(core.completed_cutoff(d + pd.Timedelta(hours=15, minutes=35, seconds=20), d, 20), 76)
        self.assertEqual(core.completed_cutoff(d + pd.Timedelta(days=1), d, 20), 76)


class Thresholds(unittest.TestCase):
    def test_param_version_and_rows_roundtrip(self):
        th = core.Thresholds.load(HERE / "prototype" / "thresholds.json")
        self.assertEqual(th.param_version, "intraday-v4b-beta250d-N60-W120-budget3.5-m0-de0e93bc")
        rows = [(g, n, a + ":00", b + ":00", k, th.budget_k_on) for g, n, a, b, k in th.rows()]
        back = sio.thresholds_from_rows(rows[::-1])
        self.assertEqual(back.param_version, th.param_version)
        self.assertEqual(len(rows), 24)

    def test_rejects_gap_and_floor(self):
        d = json.loads((HERE / "prototype" / "thresholds.json").read_text(encoding="utf-8"))
        bad = json.loads(json.dumps(d))
        bad["buckets"]["09:00-09:15"] = ["09:00", "09:10"]
        with self.assertRaises(ValueError):
            core.Thresholds.from_dict(bad)
        bad = dict(d, tick_floor_m=1.0)
        with self.assertRaises(ValueError):
            core.Thresholds.from_dict(bad)


class FakeConn:
    """psycopg 연결 흉내: execute 기록, insert_signal 은 fail_first 번 실패 후 성공."""

    def __init__(self, fail_first=0):
        self.sql, self.fail_first = [], fail_first

    @contextmanager
    def transaction(self):
        yield

    @contextmanager
    def cursor(self):
        conn = self

        class Cur:
            rowcount = 0

            def execute(self, q, p=None):
                if "anomaly_signals" in q and conn.fail_first > 0:
                    conn.fail_first -= 1
                    raise ConnectionError("끊김")
                conn.sql.append((q, p))

            def executemany(self, q, ps):
                for p in ps:
                    conn.sql.append((q, p))

            def fetchone(self):
                return ("sig-1",)

            def fetchall(self):
                return [("111110", "uuid-1")]
        yield Cur()


class Session(unittest.TestCase):
    def test_replay_session_matches_direct_judgement(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root)
            d = days[-1]
            th = low_k_thresholds(1.0)
            df, _ = nb.build(root, th, days[-2], [CODE], progress=False)
            b = core.StockBaseline.from_row(next(df.itertuples(index=False)), "uuid-1")
            closes, o = core.slot_closes(nb.read_min5(root, CODE, d), d)
            pc, po = core.slot_closes(nb.read_min5(root, PROXY, d), d)
            z, *_ = core.intraday_z(closes, o, pc, po, b.beta, b.center, b.scale)
            expect = {}
            for s in (1, -1):
                hit = np.where(s * z >= 1.0)[0]
                if len(hit):
                    expect["up" if s > 0 else "down"] = core.SLOTS[hit[0]]
            self.assertTrue(expect)
            clock = rj.ReplayClock(d)
            conn = FakeConn(fail_first=1)                    # 첫 기록 실패 → 다음 회차에 다시
            s = rj.Session(d, {CODE: b}, th, days[-2].date(), rj.ReplayBars(root, d, clock), clock, root / "out",
                           conn=conn, log=lambda m: None)
            summ = s.run()
            self.assertEqual(summ["status"], "done")
            got = {("up" if k > 0 else "down"): v for k, v in s.judge.fired[CODE].items()}
            self.assertEqual(got, expect)
            alerts = pd.read_csv(s.alerts_path, dtype=str)
            self.assertEqual(set(alerts.published), {"sig-1"})
            self.assertEqual(len(alerts), len(expect))
            self.assertEqual(len([q for q, _ in conn.sql if "anomaly_signals" in q]), len(expect))
            zl = pd.read_parquet(s.dir / "zlog.parquet")
            self.assertEqual(len(zl), 77)
            np.testing.assert_allclose(zl.z.to_numpy(float), z, rtol=1e-9, equal_nan=True)

    def test_late_open_and_holiday_stop(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root, late_day=189)                  # 마지막 날이 개장 지연일
            th = core.Thresholds.load(HERE / "prototype" / "thresholds.json")
            b = flat_baseline(CODE)
            clock = rj.ReplayClock(days[-1])
            s = rj.Session(days[-1], {CODE: b}, th, days[-2].date(), rj.ReplayBars(root, days[-1], clock), clock,
                           root / "out", log=lambda m: None)
            self.assertEqual(s.run()["status"], "no_session")      # 09:15 까지 봉이 없다 (휴장일과 같이 처리)
            clock = rj.ReplayClock(days[-1])
            clock.t = days[-1] + pd.Timedelta(hours=11)             # 늦게 띄운 경우: 첫 봉이 10:00
            s = rj.Session(days[-1], {CODE: b}, th, days[-2].date(), rj.ReplayBars(root, days[-1], clock), clock,
                           root / "out2", log=lambda m: None)
            self.assertEqual(s.run()["status"], "late_open")
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root, holiday_last=True)
            clock = rj.ReplayClock(days[-1])
            s = rj.Session(days[-1], {CODE: flat_baseline(CODE)}, th, days[-2].date(),
                           rj.ReplayBars(root, days[-1], clock), clock, root / "out", log=lambda m: None)
            self.assertEqual(s.run()["status"], "no_session")

    def test_restart_does_not_refire(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root)
            d = days[-1]
            th = low_k_thresholds(0.5)
            df, _ = nb.build(root, th, days[-2], [CODE], progress=False)
            b = core.StockBaseline.from_row(next(df.itertuples(index=False)))
            clock = rj.ReplayClock(d)
            clock.t = d + pd.Timedelta(hours=11)
            s = rj.Session(d, {CODE: b}, th, days[-2].date(), rj.ReplayBars(root, d, clock), clock, root / "out",
                           log=lambda m: None)
            s.run(once=True)
            first = len(pd.read_csv(s.alerts_path))
            clock2 = rj.ReplayClock(d)
            clock2.t = d + pd.Timedelta(hours=16)
            s2 = rj.Session(d, {CODE: b}, th, days[-2].date(), rj.ReplayBars(root, d, clock2), clock2, root / "out",
                            log=lambda m: None)
            s2.run()
            fired = s2.judge.fired[CODE]
            self.assertEqual(len(pd.read_csv(s2.alerts_path)), len(fired))
            self.assertGreaterEqual(len(fired), first)


class Kiwoom(unittest.TestCase):
    def test_bars_parse_and_paging(self):
        """첫 페이지가 오늘 봉만 담고 있으면 다음 페이지를 받는다. 부호 붙은 문자열 가격을 숫자로."""
        def row(ts, o, c):
            return {"cntr_tm": ts, "open_pric": o, "cur_prc": c, "trde_qty": "10"}
        pages = [
            ([row("20261207091000", "+1000", "-1010"), row("20261207090500", "1000", "1005")], "Y", "k1"),
            ([row("20261207090000", "+990", "+1000"), row("20261204195500", "980", "985")], "Y", "k2"),
        ]
        calls = []

        class FakeC05:
            @staticmethod
            def post(tok, api_id, path, body, cont=None, nxt=None):
                calls.append((api_id, body["stk_cd"], body["base_dt"], cont, nxt))
                lst, c, n = pages[len(calls) - 1]
                return {"stk_min_pole_chart_qry": lst, "return_code": 0}, c, n

            @staticmethod
            def _rows(j):
                return next(v for v in j.values() if isinstance(v, list))

            @staticmethod
            def to_num(x):
                return abs(float(str(x).replace("+", "").replace("-", "")))

        kb = rj.KiwoomBars.__new__(rj.KiwoomBars)
        kb.c05, kb.delay, kb.n, kb.tok = FakeC05, 0, 0, "t"
        b = kb.bars("005930", "2026-12-07")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], ("ka10080", "005930", "20261207", None, None))
        self.assertEqual(calls[1][3:], ("Y", "k1"))
        self.assertEqual(sorted(b.ts.dt.strftime("%H:%M")), ["09:00", "09:05", "09:10"])
        closes, o = core.slot_closes(b, "2026-12-07")
        self.assertEqual(o, 990.0)
        self.assertEqual(closes[:3].tolist(), [1000.0, 1005.0, 1010.0])


class SupabaseParams(unittest.TestCase):
    def test_publish_baselines_builds_rows(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            days = make_root(root)
            th = core.Thresholds.load(HERE / "prototype" / "thresholds.json")
            df, _ = nb.build(root, th, days[-2], [CODE], progress=False)
            conn = FakeConn()
            res = sio.publish_baselines(conn, th, df)
            self.assertEqual(res["baselines"], 1)
            self.assertEqual(res["missing_instruments"], [])
            th_rows = [p for q, p in conn.sql if "intraday_thresholds" in q]
            self.assertEqual(len(th_rows), 24)
            base = [p for q, p in conn.sql if "intraday_baselines" in q and "insert" in q][0]
            self.assertEqual(base[0], "uuid-1")
            self.assertEqual(len(base[12]), 77)
            self.assertTrue(all(x is None or isinstance(x, float) for x in base[12] + base[13]))

    def test_signal_params(self):
        a = {"instrument_id": "u", "direction": "up", "slot": "10:40", "bucket": "10:35-11:20",
             "stock_return": np.float64(0.06), "raw_return": 0.0618, "index_code": PROXY, "index_return": 0.0,
             "excess_return": 0.06, "beta": 0.5, "z": 6.0, "center": 0.0, "scale": 0.01, "k": 4.993, "n_window": 118}
        p = sio.signal_params(a, "2026-12-07", "pv", "2026-12-04")
        self.assertEqual(p.count("%s"), 0)
        self.assertEqual(len(p), sio.SQL_SIGNAL.count("%s"))
        self.assertIsInstance(p[6], float)


if __name__ == "__main__":
    unittest.main(verbosity=1)
