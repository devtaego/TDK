"""휴장일 달력 (app/data/krx_holidays.json, briefing 브랜치에서 가져옴) 과 그것을 쓰는 거래일 판단."""
import json
from datetime import date, datetime

from app import market_calendar as mc
from app.briefing import KST, trading_day


def test_file_is_data_analysis_holidays_format():
    p = json.loads(mc.PATH.read_text(encoding="utf-8"))
    assert p["covered_through"] >= "2026-12-31"
    assert all(date.fromisoformat(d).weekday() < 5 for d in p["holidays"] + p["provisional"])


def test_holidays_2026():
    assert not mc.is_trading_day(date(2026, 9, 24)) and mc.holiday_name(date(2026, 9, 24)) == "추석 전날"
    assert not mc.is_trading_day(date(2026, 12, 31)) and mc.holiday_name(date(2026, 12, 31)) == "연말 휴장"
    assert mc.is_trading_day(date(2026, 9, 23)) and mc.is_trading_day(date(2026, 12, 30))
    assert mc.prev_trading_day(date(2026, 10, 6)) == date(2026, 10, 2)  # 10-05 개천절 대체


def test_coverage_and_fallback(tmp_path):
    assert mc.coverage(date(2030, 1, 1)) == "unknown" and mc.is_trading_day(date(2030, 1, 1))
    try:
        mc.reload(tmp_path / "없음.json")
        assert mc.is_trading_day(date(2026, 9, 24))  # 파일이 없으면 평일 = 거래일 (예전 동작)
    finally:
        mc.reload()


def test_trading_day_skips_kr_holidays_not_us():
    """추석 연휴 다음 날 아침: 국내 종목은 연휴 전 거래일(9-23), 미국 종목은 평일 규칙 그대로."""
    now = datetime(2026, 9, 28, 8, 0, tzinfo=KST)  # 월 08:00, 9-24~9-26 추석 연휴
    assert trading_day("005930", now) == "2026-09-23"
    assert trading_day("AAPL", now) == "2026-09-25"
