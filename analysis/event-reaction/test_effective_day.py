import unittest

import pandas as pd

from sector_disclosure import disclosing_matrix, effective_trading_day


def frame(rows):
    raw = pd.DataFrame(rows, columns=["rcept_dt", "disclosed_at"])
    raw["disc_date"] = pd.to_datetime(raw["rcept_dt"], format="%Y%m%d")
    raw["disclosed_at"] = pd.to_datetime(raw["disclosed_at"])
    return raw


class EffectiveDayTest(unittest.TestCase):
    cal = pd.DatetimeIndex(["2024-03-04", "2024-03-05", "2024-03-06", "2024-03-07"])

    def test_15시30분_전이면_그날_뒤면_다음_거래일(self):
        raw = frame([("20240304", "2024-03-04 10:00"), ("20240304", "2024-03-04 15:45"),
                     ("20240305", "2024-03-05 15:29")])
        self.assertEqual(effective_trading_day(raw, self.cal).tolist(),
                         [pd.Timestamp(x) for x in ["2024-03-04", "2024-03-05", "2024-03-05"]])

    def test_시각이_없으면_접수일_다음_거래일(self):
        raw = frame([("20240304", None)])
        self.assertEqual(effective_trading_day(raw, self.cal).tolist(), [pd.Timestamp("2024-03-05")])

    def test_전날_저녁_접수분은_다음날_아침_게시로_그날_반영(self):
        raw = frame([("20240304", "2024-03-05 07:30")])
        self.assertEqual(effective_trading_day(raw, self.cal).tolist(), [pd.Timestamp("2024-03-05")])

    def test_휴장일_공시는_다음_거래일(self):
        cal = pd.DatetimeIndex(["2024-03-04", "2024-03-07"])  # 03-05, 03-06 휴장
        raw = frame([("20240306", None), ("20240305", "2024-03-05 10:00")])
        self.assertEqual(effective_trading_day(raw, cal).tolist(), [pd.Timestamp("2024-03-07")] * 2)

    def test_행렬은_접수번호로_시각을_붙인다(self):
        raw = pd.DataFrame({"rcept_no": ["R1", "R2"], "stock_code": ["A", "B"],
                            "rcept_dt": ["20240304", "20240304"], "report_nm": ["공급계약"] * 2})
        times = pd.DataFrame({"rcept_no": ["R1", "R9"], "disclosed_at": pd.to_datetime(["2024-03-04 09:10", "2024-03-04 09:10"])})
        m, out = disclosing_matrix(raw, times, self.cal, ["A", "B"])
        self.assertTrue(m.loc[pd.Timestamp("2024-03-04"), "A"])      # R1: 장중 게시 → 당일
        self.assertTrue(m.loc[pd.Timestamp("2024-03-05"), "B"])      # R2: 시각 없음 → 다음 거래일
        self.assertFalse(m.loc[pd.Timestamp("2024-03-04"), "B"])
        self.assertEqual(out["date"].tolist(), [pd.Timestamp("2024-03-04"), pd.Timestamp("2024-03-05")])


if __name__ == "__main__":
    unittest.main()
