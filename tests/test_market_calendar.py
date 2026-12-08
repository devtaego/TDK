"""휴장일 달력 (app/data/krx_holidays.json) 과 그것을 쓰는 거래일 판단."""
import json
from datetime import date, datetime

from app import clock, market_calendar as mc
from app.analysis import cause, team_anomaly
from app.structured import slots

K = clock.KST


def test_file_is_data_analysis_holidays_format():
    p = json.loads(mc.PATH.read_text(encoding="utf-8"))
    assert p["covered_through"] >= "2026-12-31"
    assert all(date.fromisoformat(d).weekday() < 5 for d in p["holidays"] + p["provisional"])
    assert "2026-07-17" in p["holidays"]  # exchange_calendars 4.13.4 가 모르는 날 (지수 일봉 실측)


def test_holidays_2026():
    assert not mc.is_trading_day(date(2026, 9, 24)) and mc.holiday_name(date(2026, 9, 24)) == "추석 전날"
    assert not mc.is_trading_day(date(2026, 12, 31)) and mc.holiday_name(date(2026, 12, 31)) == "연말 휴장"
    assert mc.is_trading_day(date(2026, 9, 23)) and mc.is_trading_day(date(2026, 12, 30))
    assert mc.holiday_name(date(2026, 12, 26)) is None  # 토요일
    assert mc.prev_trading_day(date(2026, 10, 6)) == date(2026, 10, 2)  # 10-05 개천절 대체


def test_coverage_and_fallback():
    assert mc.coverage(date(2026, 12, 8)) == "confirmed"
    assert mc.coverage(date(2027, 3, 1)) == "provisional" and not mc.is_trading_day(date(2027, 3, 1))
    assert mc.coverage(date(2030, 1, 1)) == "unknown"
    assert mc.is_trading_day(date(2030, 1, 1))  # 모르는 날은 평일 = 거래일 (예전 동작)


def test_missing_file_falls_back_to_weekdays(tmp_path):
    try:
        mc.reload(tmp_path / "없음.json")
        assert mc.is_trading_day(date(2026, 9, 24))
    finally:
        mc.reload()
    assert not mc.is_trading_day(date(2026, 9, 24))


def test_move_day_skips_holidays():
    cases = [
        (datetime(2026, 9, 28, 8, 0, tzinfo=K), date(2026, 9, 23), "지난 수요일"),  # 추석 연휴 다음 월요일 아침
        (datetime(2026, 9, 24, 10, 0, tzinfo=K), date(2026, 9, 23), "어제"),        # 추석 전날 (휴장) 장 시간
        (datetime(2026, 10, 6, 8, 0, tzinfo=K), date(2026, 10, 2), "지난 금요일"),  # 개천절 대체 다음 날
        (datetime(2027, 1, 1, 10, 0, tzinfo=K), date(2026, 12, 30), "수요일"),      # 신정, 12-31 연말 휴장 (같은 주)
        (datetime(2026, 7, 17, 14, 0, tzinfo=K), date(2026, 7, 16), "어제"),        # 제헌절
    ]
    for now, d, w in cases:
        assert clock.move_day(now) == d, now
        assert clock.move_word(now) == w, now


def test_sessions_and_windows_on_holidays():
    assert slots.kr_session_at(datetime(2026, 7, 17, 10, 0, tzinfo=K)) == "closed"
    assert slots.kr_session_at(datetime(2026, 7, 16, 10, 0, tzinfo=K)) == "regular"
    assert slots.previous_kr_close(datetime(2026, 10, 6, 8, 0, tzinfo=K)) == datetime(2026, 10, 2, 15, 30, tzinfo=K)
    assert slots.previous_kr_close(datetime(2026, 10, 6, 16, 0, tzinfo=K)) == datetime(2026, 10, 6, 15, 30, tzinfo=K)
    assert not team_anomaly.kr_session_open(datetime(2026, 9, 25, 11, 0, tzinfo=K))
    # 연휴 다음 날 움직임의 공시 창은 연휴 전 마지막 거래일 15:30 부터
    start, _ = cause.window(date(2026, 9, 28), datetime(2026, 9, 28, 16, 0, tzinfo=K))
    assert start == datetime(2026, 9, 23, 15, 30, tzinfo=K)


def test_year_end_holiday_disclosures_count_for_next_session():
    """연말 휴장일(12-31)은 증시만 쉬고 DART 는 연다 (2021~2025 해마다 상장사 공시 250~430건).
    그 공시는 새해 첫 거래일 움직임의 원인 창과 아침 공시 조회 범위에 들어가야 한다."""
    start, end = cause.window(date(2026, 1, 2), datetime(2026, 1, 2, 16, 0, tzinfo=K))
    t = datetime(2025, 12, 31, 16, 10, tzinfo=K)
    assert start == datetime(2025, 12, 30, 15, 30, tzinfo=K) and start < t <= end
    assert slots.previous_kr_close(datetime(2026, 1, 2, 8, 0, tzinfo=K)) == datetime(2025, 12, 30, 15, 30, tzinfo=K)
    assert (date(2026, 1, 2) - mc.prev_trading_day(date(2026, 1, 2))).days == 3  # market.disclosures 조회 일수
