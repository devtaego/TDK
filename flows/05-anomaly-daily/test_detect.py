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
        ser = build_series(close, vol, index_close, vol_min=10, jump=0.305, win=5)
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
        out = build_series(s, v, i, beta=beta)
        exp1 = np.log(52.5 / 50) - 0.5 * np.log(110 / 100)
        self.assertAlmostEqual(out["eps_j"].iloc[1], exp1)
        self.assertTrue(np.isnan(out["eps_j"].iloc[2]))         # β 없는 날은 보류
        base = build_series(s, v, i)                             # beta=None → β=1
        self.assertAlmostEqual(base["eps_j"].iloc[1], np.log(52.5 / 50) - np.log(110 / 100))


if __name__ == "__main__":
    unittest.main()
