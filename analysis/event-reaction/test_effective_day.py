import unittest

import pandas as pd

from sector_disclosure import disclosing_matrix, effective_trading_day


class EffectiveDayTest(unittest.TestCase):
    def test_same_day_before_close_and_next_day_otherwise(self):
        cal = pd.DatetimeIndex(["2024-03-04", "2024-03-05", "2024-03-06", "2024-03-07"])
        raw = pd.DataFrame({
            "stock_code": ["A", "A", "B", "D"],
            "rcept_dt": ["20240304", "20240305", "20240304", "20240304"],
            "report_nm": ["공급계약"] * 4,
        })
        raw["disc_date"] = pd.to_datetime(raw["rcept_dt"], format="%Y%m%d")
        kind = pd.DataFrame({
            "stock_code": ["A", "A", "D", "D"],
            "time": pd.to_datetime(["2024-03-04 10:00", "2024-03-05 16:00",
                                    "2024-03-04 09:30", "2024-03-04 15:45"]),
        })
        got = effective_trading_day(raw, kind, cal).tolist()
        want = [pd.Timestamp(x) for x in ["2024-03-04", "2024-03-06", "2024-03-05", "2024-03-05"]]
        self.assertEqual(got, want)

    def test_holiday_disclosure_goes_to_next_trading_day(self):
        cal = pd.DatetimeIndex(["2024-03-04", "2024-03-07"])  # 03-06 휴장
        raw = pd.DataFrame({"stock_code": ["C"], "rcept_dt": ["20240306"], "report_nm": ["공급계약"]})
        raw["disc_date"] = pd.to_datetime(raw["rcept_dt"], format="%Y%m%d")
        kind = pd.DataFrame({"stock_code": pd.Series([], dtype=str), "time": pd.to_datetime([])})
        self.assertEqual(effective_trading_day(raw, kind, cal).tolist(), [pd.Timestamp("2024-03-07")])

    def test_matrix_marks_effective_day(self):
        cal = pd.DatetimeIndex(["2024-03-04", "2024-03-05", "2024-03-06"])
        raw = pd.DataFrame({"stock_code": ["A"], "rcept_dt": ["20240304"], "report_nm": ["공급계약"]})
        kind = pd.DataFrame({"stock_code": ["A"], "time": pd.to_datetime(["2024-03-04 15:40"])})
        m, out = disclosing_matrix(raw, kind, cal, ["A", "B"])
        self.assertTrue(m.loc[pd.Timestamp("2024-03-05"), "A"])
        self.assertFalse(m.loc[pd.Timestamp("2024-03-04"), "A"])
        self.assertEqual(out["date"].iloc[0], pd.Timestamp("2024-03-05"))


if __name__ == "__main__":
    unittest.main()
