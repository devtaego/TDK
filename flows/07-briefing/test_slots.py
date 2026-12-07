import unittest
from datetime import datetime, time

from air_briefing.slots import (KST, build_window, previous_kr_close, slot_for_local_time,
                                us_session_at)

CFG = {"events_since": "prev_kr_close", "schedule_until": "today_end"}


class SlotTest(unittest.TestCase):
    def test_night_slot_is_premarket_in_winter_and_regular_in_summer(self):
        # 22:30 KST: 겨울(EST)은 08:30 ET → 프리마켓, 여름(EDT)은 09:30 ET → 정규장
        self.assertEqual(us_session_at(datetime(2026, 12, 8, 22, 30, tzinfo=KST)), "pre")
        self.assertEqual(us_session_at(datetime(2026, 7, 8, 22, 30, tzinfo=KST)), "regular")

    def test_morning_us_market_closed(self):
        self.assertEqual(us_session_at(datetime(2026, 12, 8, 7, 30, tzinfo=KST)), "after")
        self.assertEqual(us_session_at(datetime(2026, 12, 8, 10, 30, tzinfo=KST)), "closed")

    def test_monday_morning_looks_back_to_friday_close(self):
        mon = datetime(2026, 12, 7, 7, 30, tzinfo=KST)  # 월요일
        self.assertEqual(previous_kr_close(mon), datetime(2026, 12, 4, 15, 30, tzinfo=KST))

    def test_tuesday_morning_looks_back_to_monday_close(self):
        tue = datetime(2026, 12, 8, 7, 30, tzinfo=KST)
        self.assertEqual(previous_kr_close(tue), datetime(2026, 12, 7, 15, 30, tzinfo=KST))

    def test_window(self):
        w = build_window("morning", datetime(2026, 12, 8, 7, 30, tzinfo=KST), CFG)
        self.assertEqual(w.events_from, datetime(2026, 12, 7, 15, 30, tzinfo=KST))
        self.assertEqual(w.schedule_to, datetime(2026, 12, 8, 23, 59, tzinfo=KST))
        self.assertEqual(w.kr_session, "closed")

    def test_naive_time_rejected(self):
        with self.assertRaises(ValueError):
            build_window("morning", datetime(2026, 12, 8, 7, 30), CFG)

    def test_app_alarm_mapping(self):
        # user_settings.data.weekday_alarms 실제 값: 07:00, 12:10, 18:30, 23:00
        self.assertEqual([slot_for_local_time(time(*t)) for t in [(7, 0), (12, 10), (18, 30), (23, 0)]],
                         ["morning", "midday", "close", "night"])


if __name__ == "__main__":
    unittest.main()
