import unittest

import numpy as np

from air_anomaly.detect import detect_alerts, min_valid, robust_z, robust_z_masked
from air_anomaly.series import build_series
import pandas as pd


class TestDetect(unittest.TestCase):
    def test_z_uses_only_past_values(self):
        rng = np.random.default_rng(0)
        eps = rng.normal(0, 0.01, 300)
        z1 = robust_z(eps, 20)
        t = 150
        eps2 = eps.copy()
        eps2[t + 1:] = 99.0
        z2 = robust_z(eps2, 20)
        np.testing.assert_array_equal(z1[: t + 1], z2[: t + 1])

    def test_hysteresis_up(self):
        z = np.array([0, 3, 3, 1, 3, 0, 3], dtype=float)
        up, dn = detect_alerts(z, k_on=2.5, k_off=1.5, cooldown=0)
        self.assertEqual(np.flatnonzero(up).tolist(), [1, 4, 6])
        self.assertFalse(dn.any())

    def test_cooldown(self):
        z = np.array([0, 3, 0, 3, 0, 3], dtype=float)
        up, _ = detect_alerts(z, k_on=2.5, k_off=1.5, cooldown=2)
        self.assertEqual(np.flatnonzero(up).tolist(), [1, 5])

    def test_min_valid_blocks_thin_baseline(self):
        base = np.full(30, np.nan)
        base[:10] = np.random.default_rng(1).normal(0, 0.01, 10)  # 유효 10개뿐
        judge = np.zeros(30)
        judge[25] = 0.5
        z = robust_z_masked(judge, base, window=20, min_valid_count=min_valid(20, 0.8))  # 16 필요
        self.assertTrue(np.isnan(z[25]))

    def test_jump_day_kept_for_judgment_but_not_baseline(self):
        rng = np.random.default_rng(2)
        base = rng.normal(0, 0.01, 120)
        judge = base.copy()
        judge[100] = 0.30  # 큰 점프
        base_masked = base.copy()
        base_masked[100:106] = np.nan
        z = robust_z_masked(judge, base_masked, window=60, min_valid_count=48)
        self.assertTrue(np.isfinite(z[100]))
        self.assertGreater(z[100], 10)

    def test_series_masks(self):
        idx = pd.date_range("2024-01-01", periods=12, freq="B")
        close = pd.Series([100, 101, 102, 140, 141, 142, 143, 144, 145, 146, 147, 148], index=idx, dtype=float)
        vol = pd.Series([1e5] * 12, index=idx)
        vol.iloc[2] = 5  # 거래량 10주 이하
        index_close = pd.Series(np.linspace(100, 110, 12), index=idx)
        ser = build_series(close, vol, index_close, pd.Series(1.0, index=close.index), vol_min=10, jump=0.305, win=5)
        self.assertTrue(np.isnan(ser["eps_j"].iloc[2]))          # 규칙 1
        self.assertTrue(ser["jump"].iloc[3])                      # 점프 37% 감지
        self.assertFalse(np.isnan(ser["eps_j"].iloc[3]))          # 판정에는 남김
        self.assertTrue(np.isnan(ser["eps_b"].iloc[3]))           # 기준선에서는 제외
        self.assertTrue(np.isnan(ser["eps_b"].iloc[8]))           # 점프 후 5거래일
        self.assertFalse(np.isnan(ser["eps_b"].iloc[9]))          # 그 다음 날부터 복귀

    def test_build_series_beta(self):
        idx = pd.bdate_range("2026-01-01", periods=4)
        i = pd.Series([100.0, 110.0, 110.0, 99.0], index=idx)
        s = pd.Series([50.0, 52.5, 52.5, 51.0], index=idx)
        v = pd.Series(1000.0, index=idx)
        beta = pd.Series([0.5, 0.5, np.nan, 0.5], index=idx)
        out = build_series(s, v, i, beta)
        exp1 = np.log(52.5 / 50) - 0.5 * np.log(110 / 100)
        self.assertAlmostEqual(out["eps_j"].iloc[1], exp1)
        self.assertTrue(np.isnan(out["eps_j"].iloc[2]))         # β 없는 날은 보류



class TestPanelAndUniverse(unittest.TestCase):
    """2026-12-08: 791종목 격자 탐색용 행렬판, 유니버스 규칙, Supabase 기록 인자."""

    def test_hysteresis_matrix_matches_detect_alerts(self):
        from air_anomaly.panel import hysteresis_matrix
        rng = np.random.default_rng(3)
        T, S = 300, 6
        Z = rng.normal(0, 2, (T, S))
        Z[rng.random((T, S)) < 0.15] = np.nan               # 보류일
        pos = np.cumsum(np.ones((T, S), dtype=np.int64), axis=0) - 1
        for k_on, k_off, cd in [(2.5, 1.0, 0), (3.0, 2.0, 5), (2.0, 0.5, 3)]:
            up, dn = hysteresis_matrix(Z, pos, k_on, k_off, cd)
            for s in range(S):
                u, d = detect_alerts(Z[:, s], k_on, k_off, cd)
                np.testing.assert_array_equal(up[:, s], u)
                np.testing.assert_array_equal(dn[:, s], d)

    def test_grid_matrix_equals_reference(self):
        import run_validation as rv
        rng = np.random.default_rng(5)
        cfg = {"min_history_ratio": 0.8, "selection": ["2020-01-01", "2020-12-31"],
               "evaluation": ["2021-01-01", "2021-06-30"],
               "grid": {"N": [20, 40], "k_on": [2.5, 3.0], "k_off": [1.0, 2.0], "cooldown": [0, 3]}}
        prep = {}
        all_days = pd.bdate_range("2019-06-03", "2021-06-30")
        for j in range(5):
            days = all_days[j * 7:]                             # 종목마다 시작일이 다르다
            n = len(days)
            eps = rng.standard_t(3, n) * 0.01
            eps[rng.random(n) < 0.05] = np.nan
            nxt = np.full(n, np.nan)
            nxt[:-1] = np.abs(eps[1:])
            prep[f"S{j}"] = {"name": f"S{j}", "dates": days, "eps_j": eps, "eps_b": eps.copy(), "nxt": nxt,
                             "sel": rv.period_mask(days, cfg["selection"]), "ev": rv.period_mask(days, cfg["evaluation"])}
        a = rv.run_grid(prep, cfg)
        b = rv.run_grid_reference(prep, cfg)
        m = a.merge(b, on=["N", "k_on", "k_off", "cooldown"], suffixes=("_m", "_r"))
        self.assertEqual(len(m), len(a))
        for c in ["median_monthly", "max_monthly", "pooled_lift"]:
            np.testing.assert_allclose(m[c + "_m"], m[c + "_r"], rtol=1e-12)
        np.testing.assert_array_equal(m["total_alerts_m"], m["total_alerts_r"])

    def test_active_months_counts_judgeable_days(self):
        import run_validation as rv
        z = np.array([np.nan] * 21 + [0.1] * 42)
        mask = np.ones(63, dtype=bool)
        self.assertEqual(rv.active_months(z, mask), 2.0)    # 판정 못 한 21일은 분모에서 빠진다

    def test_universe_rule(self):
        import tempfile
        from pathlib import Path
        from air_anomaly.universe import kospi_common, stock_list
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "hist_min5" / "NONE").mkdir(parents=True)
            rows = [("000020", "0", "False", "False", "False", "False"),   # 보통주
                    ("000025", "0", "False", "False", "False", "False"),   # 우선주
                    ("088980", "0", "False", "False", "True", "False"),    # 인프라펀드
                    ("007610", "0", "False", "False", "False", "True"),    # 기본 제외
                    ("069500", "0", "True", "False", "False", "False"),    # ETF
                    ("247540", "10", "False", "False", "False", "False"),  # 코스닥
                    ("000040", "0", "False", "False", "False", "False")]   # 5분봉 없음
            pd.DataFrame(rows, columns=["code", "market_code", "etf_etn", "spac", "fund_other", "excluded_default"]) \
                .assign(name="x").to_csv(root / "stock_universe_flags.csv", index=False, encoding="utf-8-sig")
            for c, *_ in rows:
                if c != "000040":
                    (root / "hist_min5" / "NONE" / f"{c}.parquet").write_bytes(b"")
            self.assertEqual(kospi_common(root), [{"code": "000020", "name": "x", "index": "001"}])
            self.assertEqual(stock_list({"universe": "stocks", "stocks": [{"code": "1"}]}, root), [{"code": "1"}])
            with self.assertRaises(SystemExit):
                stock_list({"universe": "all"}, root)

    def test_publish_params(self):
        from contextlib import contextmanager
        import publish
        cands = pd.DataFrame([{"date": "2026-12-04", "code": "002240", "direction": "up", "stock_return": 0.12,
                               "raw_return": 0.13, "index_code": "001", "index_return": -0.05, "excess_return": 0.139,
                               "beta": np.float32(0.317), "z_score": 8.18, "baseline_window": 120,
                               "baseline_median": -0.0025, "baseline_scale": 0.0173, "baseline_count": 120,
                               "baseline_min_valid": 96, "threshold_on": 3.5, "threshold_off": 2.0, "cooldown": 0,
                               "param_version": "pv"},
                              {"date": "2026-12-04", "code": "999990", "direction": "down", "stock_return": np.nan,
                               "raw_return": 0, "index_code": "001", "index_return": 0, "excess_return": 0, "beta": 1,
                               "z_score": -4, "baseline_window": 120, "baseline_median": 0, "baseline_scale": 1,
                               "baseline_count": 120, "baseline_min_valid": 96, "threshold_on": 3.5,
                               "threshold_off": 2.0, "cooldown": 0, "param_version": "pv"}])
        sent = []

        class Conn:
            @contextmanager
            def transaction(self):
                yield

            @contextmanager
            def cursor(self):
                class C:
                    def execute(self, q, p=None):
                        self.q = q
                        if "anomaly_signals" in q:
                            sent.append(p)

                    def fetchall(self):
                        return [("002240", "uuid-1")]

                    def fetchone(self):
                        return ("sig",)
                yield C()
        res = publish.publish_candidates(Conn(), cands)
        self.assertEqual(res, {"inserted": 1, "duplicate": 0, "missing_instruments": ["999990"]})
        self.assertEqual(len(sent[0]), publish.SQL_SIGNAL.count("%s"))
        self.assertIsInstance(sent[0][7], float)               # numpy float32 → float
        self.assertEqual(sent[0][0], "uuid-1")

    def test_publish_run_records_day_and_holds(self):
        """판정한 거래일마다 실행 1행 + 보류 종목 (마이그레이션 31). 보류 이유는 셋으로 나눈다."""
        from contextlib import contextmanager
        import publish
        status = pd.DataFrame([
            {"date": "2026-12-09", "code": "000020", "status": "normal", "excess_return": 0.001,
             "baseline_count": 120, "baseline_min_valid": 96},
            {"date": "2026-12-09", "code": "004310", "status": "alert", "excess_return": 0.26,
             "baseline_count": 120, "baseline_min_valid": 96},
            {"date": "2026-12-09", "code": "002210", "status": "hold", "excess_return": 0.005,
             "baseline_count": 89, "baseline_min_valid": 96},
            {"date": "2026-12-09", "code": "001770", "status": "hold", "excess_return": np.nan,
             "baseline_count": 70, "baseline_min_valid": 96},
            {"date": "2026-12-09", "code": "123450", "status": "no_data"},
            {"date": "2026-12-09", "code": "999990", "status": "hold", "excess_return": np.nan,
             "baseline_count": 0, "baseline_min_valid": 96},
        ])
        calls = []

        class Conn:
            @contextmanager
            def transaction(self):
                yield

            @contextmanager
            def cursor(self):
                class C:
                    def execute(self, q, p=None):
                        calls.append((q, p))

                    def fetchall(self):
                        return [("002210", "u1"), ("001770", "u2"), ("123450", "u3")]
                yield C()
        res = publish.publish_run(Conn(), "2026-12-09", status, "pv")
        self.assertEqual(res, {"universe": 6, "normal": 1, "alert": 1, "hold": 4,
                               "hold_reasons": {"short_history": 1, "no_value": 1, "no_data": 1},
                               "missing_instruments": ["999990"]})
        run = next(p for q, p in calls if "anomaly_runs" in q)
        self.assertEqual(len(run), publish.SQL_RUN.count("%s"))
        self.assertEqual(run[2:], (6, 1, 1, 4))
        self.assertTrue(any("delete from air.anomaly_holds" in q for q, _ in calls))  # 다시 돌리면 바꿔 넣는다
        holds = [p for q, p in calls if "insert into air.anomaly_holds" in q]
        self.assertEqual([(h[3], h[4], h[5]) for h in holds],
                         [("002210", "short_history", 89), ("001770", "no_value", 70), ("123450", "no_data", None)])
        self.assertEqual(len(holds[0]), publish.SQL_HOLD.count("%s"))


if __name__ == "__main__":
    unittest.main()
