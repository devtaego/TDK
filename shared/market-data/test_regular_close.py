import unittest

import numpy as np
import pandas as pd

from regular_close import SRC_DAILY, SRC_MIN5, SRC_MISSING, attach_regular, regular_from_min5


def bars(day, items):
    return pd.DataFrame({"ts": [pd.Timestamp(f"{day} {hm}") for hm, _, _ in items],
                         "close": [c for _, c, _ in items], "volume": [v for _, _, v in items]})


class TestRegularClose(unittest.TestCase):
    def test_uses_1530_bar_not_after_market(self):
        m = bars("2026-10-05", [("09:00", 100, 5), ("15:15", 101, 5), ("15:30", 102, 7),
                                ("15:35", 102, 0), ("16:00", 105, 3), ("19:55", 110, 2)])
        r = regular_from_min5(m)
        self.assertEqual(r.close_regular.tolist(), [102.0])
        self.assertEqual(r.volume_regular.tolist(), [17.0])   # 애프터마켓 거래량 제외
        self.assertEqual(r.last_bar.tolist(), ["15:30"])

    def test_no_closing_auction_uses_last_regular_trade(self):
        m = bars("2026-10-05", [("09:00", 100, 5), ("14:50", 99, 1), ("16:10", 120, 1)])
        r = regular_from_min5(m)
        self.assertEqual(r.close_regular.tolist(), [99.0])
        self.assertEqual(r.last_bar.tolist(), ["14:50"])

    def test_attach_before_and_after_cutoff(self):
        daily = pd.DataFrame({"date": ["2026-09-11", "2026-09-14", "2026-09-15"],
                              "close": [100.0, 110.0, 120.0], "volume": [50.0, 60.0, 70.0]})
        m = bars("2026-09-14", [("09:00", 101, 4), ("15:30", 103, 6), ("19:55", 110, 9)])
        out = attach_regular(daily, regular_from_min5(m))
        self.assertEqual(out.close_regular.tolist()[:2], [100.0, 103.0])
        self.assertTrue(np.isnan(out.close_regular.iloc[2]))          # 5분봉 없음 → 20:00 값으로 채우지 않는다
        self.assertEqual(out.close_regular_src.tolist(), [SRC_DAILY, SRC_MIN5, SRC_MISSING])
        self.assertEqual(out.volume_regular.tolist()[:2], [50.0, 10.0])
        self.assertEqual(out.close.tolist(), [100.0, 110.0, 120.0])    # 원래 종가는 보존

    def test_no_min5_file(self):
        daily = pd.DataFrame({"date": ["2026-09-15"], "close": [120.0], "volume": [70.0]})
        out = attach_regular(daily, None)
        self.assertEqual(out.close_regular_src.tolist(), [SRC_MISSING])


if __name__ == "__main__":
    unittest.main()
