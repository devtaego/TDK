"""휴장일 달력 (app/data/krx_holidays.json, briefing 브랜치에서 가져옴) 과 그것을 쓰는 거래일 판단."""
import json
from datetime import date, datetime

from app import market_calendar as mc
from app import clock
from app.briefing import KST, before_open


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


def test_move_day_skips_kr_holidays():
    """추석 연휴 다음 날 아침: 키움 등락률은 연휴 전 거래일(9-23) 것. 휴장일 장중에도 '장 전'으로 본다."""
    assert clock.move_day(datetime(2026, 9, 28, 8, 0, tzinfo=KST)) == date(2026, 9, 23)
    assert clock.move_day(datetime(2026, 9, 28, 10, 0, tzinfo=KST)) == date(2026, 9, 28)
    assert before_open(datetime(2026, 9, 24, 11, 0, tzinfo=KST))  # 추석 전날(평일 휴장) 낮
    assert not before_open(datetime(2026, 9, 23, 11, 0, tzinfo=KST))
