import unittest

import numpy as np
import pandas as pd

from beta import rolling_dimson, vasicek


def make(n=600, betas=(0.3, 1.2), lag_share=(0.0, 0.0), seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=n)
    m = pd.Series(rng.normal(0, 0.01, n), index=idx)
    cols = {}
    for k, (b, ls) in enumerate(zip(betas, lag_share)):
        e = rng.normal(0, 0.01, n)
        cols[f"S{k}"] = b * (1 - ls) * m + b * ls * m.shift(1).fillna(0) + e
    return pd.DataFrame(cols), m


class TestBeta(unittest.TestCase):
    def test_recovers_beta(self):
        R, m = make()
        out = rolling_dimson(R, m, window=250, min_obs=120)
        last = out["beta"].iloc[-1]
        self.assertAlmostEqual(last["S0"], 0.3, delta=0.2)
        self.assertAlmostEqual(last["S1"], 1.2, delta=0.2)

    def test_dimson_catches_lagged_reaction(self):
        R, m = make(betas=(1.0,), lag_share=(0.5,))
        out = rolling_dimson(R, m, window=250, min_obs=120)
        self.assertAlmostEqual(out["beta"]["S0"].iloc[-1], 1.0, delta=0.2)      # b0+b1
        self.assertLess(out["beta_ols"]["S0"].iloc[-1], 0.75)                  # b0만 보면 낮게 잡힌다

    def test_uses_only_past(self):
        R, m = make()
        a = rolling_dimson(R, m)["beta"]
        R2 = R.copy(); R2.iloc[400:] = 5.0
        b = rolling_dimson(R2, m)["beta"]
        pd.testing.assert_frame_equal(a.iloc[:401], b.iloc[:401])          # 400행 값은 399행까지만 쓴다

    def test_nan_days_excluded_and_min_obs(self):
        R, m = make(n=300)
        R.iloc[:200, 0] = np.nan
        out = rolling_dimson(R, m, window=250, min_obs=120)
        self.assertTrue(np.isnan(out["beta"]["S0"].iloc[-1]))                # 유효 99개 < 120
        self.assertFalse(np.isnan(out["beta"]["S1"].iloc[-1]))

    def test_vasicek_shrinks_and_fills(self):
        idx = pd.bdate_range("2024-01-01", periods=1)
        bh = pd.DataFrame([[0.2, 0.4, 0.3, 2.0, np.nan]], index=idx, columns=list("ABCDE"))
        se = pd.DataFrame([[0.05, 0.05, 0.05, 1.0, np.nan]], index=idx, columns=list("ABCDE"))
        g = pd.Series("G", index=list("ABCDE"))
        b, pr, w = vasicek(bh, se, g)
        self.assertAlmostEqual(pr.iloc[0, 0], 0.35)
        self.assertLess(abs(b["D"].iloc[0] - 0.35), abs(2.0 - 0.35))          # 잡음 큰 β̂는 크게 당겨진다
        self.assertGreater(w["A"].iloc[0], w["D"].iloc[0])
        self.assertAlmostEqual(b["E"].iloc[0], 0.35)                           # β̂ 없음 → 사전중앙값


if __name__ == "__main__":
    unittest.main()
