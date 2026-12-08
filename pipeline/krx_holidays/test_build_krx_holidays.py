"""휴장일 달력 만들기 테스트 (네트워크·실데이터 없이)."""
from datetime import date

import pandas as pd
import pytest

pytest.importorskip("pandas")
pytest.importorskip("holidays")

from pipeline.krx_holidays import build_krx_holidays as b  # noqa: E402


def _trading(start, end, closed):
    return pd.DatetimeIndex([d for d in pd.bdate_range(start, end) if d.date() not in closed])


def test_rule_knows_labor_day_year_end_and_2026_constitution_day():
    r = b.rule_closures(date(2026, 1, 1), date(2026, 12, 31))
    assert date(2026, 5, 1) in r                      # 노동절
    assert date(2026, 7, 17) in r                     # 2026년부터 다시 공휴일
    assert r[date(2026, 12, 31)] == b.NAME_YEAR_END
    assert date(2026, 12, 30) not in r


def test_year_end_moves_to_last_weekday():
    assert b.last_weekday_of_year(2022) == date(2022, 12, 30)   # 12-31 토
    assert b.last_weekday_of_year(2023) == date(2023, 12, 29)   # 12-31 일


def test_build_marks_status_and_matches_observed():
    closed = {date(2026, 9, 24), date(2026, 9, 25), date(2026, 10, 5), date(2026, 10, 9)}
    days = _trading("2026-09-01", "2026-10-30", closed)
    df, check = b.build(days, covered_through=date(2026, 12, 31), provisional_through=date(2027, 12, 31))
    assert check["rule_matches_observed"], check
    st = dict(zip(df["date"].dt.date, df["status"]))
    assert st[date(2026, 9, 25)] == "observed"
    assert st[date(2026, 12, 25)] == "scheduled"
    assert st[date(2027, 2, 9)] == "provisional"


def test_mismatch_is_reported():
    days = _trading("2026-09-01", "2026-10-30", {date(2026, 9, 24), date(2026, 9, 25), date(2026, 10, 5)})
    _, check = b.build(days, date(2026, 12, 31), date(2027, 12, 31))   # 10-09 한글날에 열린 것처럼
    assert not check["rule_matches_observed"]
    assert check["extra_in_rule"] == ["2026-10-09"]


def test_payload_is_data_analysis_format():
    days = _trading("2026-11-02", "2026-12-04", set())
    df, check = b.build(days, date(2026, 12, 31), date(2027, 12, 31))
    p = b.holidays_payload(df, check, date(2026, 12, 31), date(2027, 12, 31), "t")
    assert p["covered_through"] == "2026-12-31"
    assert p["holidays"] == ["2026-12-25", "2026-12-31"]
    assert "2027-12-31" in p["provisional"] and p["names"]["2026-12-31"] == b.NAME_YEAR_END
