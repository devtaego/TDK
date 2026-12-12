import pytest

from app.clients.index_fred import parse_latest


def test_latest_value_and_change_from_two_observations():
    obs = [{"date": "2026-12-04", "value": "24186.78"}, {"date": "2026-12-03", "value": "24773.02"}]
    q = parse_latest("나스닥 종합", obs)
    assert q.name == "나스닥 종합"
    assert q.value == pytest.approx(24186.78)
    assert q.change_rate == pytest.approx((24186.78 / 24773.02 - 1) * 100)


def test_skips_missing_values():
    obs = [{"date": "2026-12-05", "value": "."}, {"date": "2026-12-04", "value": "100"}, {"date": "2026-12-03", "value": "98"}]
    assert parse_latest("x", obs).value == 100.0


def test_too_few_observations_raises():
    with pytest.raises(ValueError):
        parse_latest("x", [{"date": "2026-12-04", "value": "100"}])
