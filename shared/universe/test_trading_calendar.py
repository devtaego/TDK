"""거래일 캘린더 단위 테스트 (외부 데이터 없이 돈다)."""
import unittest

import pandas as pd

from trading_calendar import FutureDateUnknown, TradingCalendar

# 2026-12-01(화) ~ 12-11(금). 12-05(토), 12-06(일)은 주말, 12-09(수)는 임시휴장 가정.
DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04",
        "2026-12-07", "2026-12-08", "2026-12-10", "2026-12-11"]


class TestCalendar(unittest.TestCase):
    def setUp(self):
        self.cal = TradingCalendar(DAYS, holidays=["2026-12-25"], holidays_through="2026-12-31")

    def test_weekend_is_not_trading_day(self):
        self.assertFalse(self.cal.is_trading_day("2026-12-05"))
        self.assertTrue(self.cal.is_trading_day("2026-12-04"))

    def test_previous_skips_weekend(self):
        # 월요일(12-07)의 직전 거래일은 금요일(12-04)이지 일요일이 아니다
        self.assertEqual(self.cal.previous_trading_day("2026-12-07"), pd.Timestamp("2026-12-04"))

    def test_next_skips_holiday_gap(self):
        self.assertEqual(self.cal.next_trading_day("2026-12-08"), pd.Timestamp("2026-12-10"))

    def test_after_close_moves_to_next_session(self):
        # 금요일 18:00 공개 -> 월요일에 반응
        self.assertEqual(self.cal.first_tradable_after("2026-12-04 18:00"), pd.Timestamp("2026-12-07"))

    def test_during_session_stays_same_day(self):
        self.assertEqual(self.cal.first_tradable_after("2026-12-04 10:00"), pd.Timestamp("2026-12-04"))

    def test_weekend_release_moves_to_monday(self):
        self.assertEqual(self.cal.first_tradable_after("2026-12-05 09:00"), pd.Timestamp("2026-12-07"))

    def test_shift_counts_sessions_not_days(self):
        # 12-08 -> (1) 12-07 -> (2) 12-04. 주말을 건너뛰므로 달력상 4일 전이다
        self.assertEqual(self.cal.shift("2026-12-08", -2), pd.Timestamp("2026-12-04"))
        self.assertEqual(self.cal.shift("2026-12-08", -3), pd.Timestamp("2026-12-03"))

    def test_notify_day_before_is_calendar_day(self):
        # 월요일 예정이면 일요일에 알린다. 발송은 주말에도 되므로 글자 그대로 하루 전이다
        self.assertEqual(TradingCalendar.notify_day_before("2026-12-07"), pd.Timestamp("2026-12-06"))
        self.assertEqual(TradingCalendar.notify_day_before("2026-12-08"), pd.Timestamp("2026-12-07"))

    def test_last_session_before_skips_weekend(self):
        # 장에서 조치해야 하는 안내는 직전 거래일을 쓴다. 월요일 예정이면 금요일
        self.assertEqual(self.cal.last_session_before("2026-12-07"), pd.Timestamp("2026-12-04"))

    def test_delivery_day_includes_weekend(self):
        # 알림 발송은 주말에도 된다
        self.assertTrue(TradingCalendar.is_delivery_day("2026-12-05"))

    def test_future_weekday_uses_holiday_list(self):
        self.assertTrue(self.cal.is_trading_day("2026-12-24"))   # 평일, 공휴일 아님
        self.assertFalse(self.cal.is_trading_day("2026-12-25"))  # 공휴일 목록에 있음

    def test_future_beyond_coverage_raises(self):
        with self.assertRaises(FutureDateUnknown):
            self.cal.is_trading_day("2027-03-02")


if __name__ == "__main__":
    unittest.main(verbosity=2)
