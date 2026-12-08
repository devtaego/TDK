"""ECOS 일별 시장 지표 검증 (네트워크 없이)."""
import json
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("duckdb")

from pipeline.ecos_market import collect_market_rates as c  # noqa: E402

HERE = Path(__file__).resolve().parent
REG = json.loads((HERE / "market-rates-registry.json").read_text(encoding="utf-8"))
FX = next(d for d in REG["definitions"] if d["series_id"] == "KR_USDKRW_CLOSE")
KTB = next(d for d in REG["definitions"] if d["series_id"] == "KR_KTB_3Y")
CAL = c.TradingDays(c.DEFAULT_HOLIDAYS)


def raw(d, day, value):
    return {"STAT_CODE": d["table_code"], "UNIT_NAME": d["unit"], "TIME": day, "DATA_VALUE": value,
            "ITEM_CODE1": d["items"][0], "ITEM_CODE2": None, "ITEM_CODE3": None, "ITEM_CODE4": None}


# 2026-09-21(월) ~ 10-02(금): 9-24·25 추석 휴장
TRADING = ["20260921", "20260922", "20260923", "20260928", "20260929", "20260930", "20261001", "20261002"]


def norm(d, days, values=None, end=date(2026, 10, 2), sanity=None):
    values = values or ["4.0"] * len(days)
    return c.normalize_market(d, [raw(d, x, v) for x, v in zip(days, values)], date(2026, 9, 21), end, CAL, sanity)


def test_market_days_pass_and_holiday_values_are_reported():
    obs, rep = norm(FX, TRADING[:3] + ["20260924"] + TRADING[3:], ["1380"] * 9)
    assert rep["rows"] == 9 and rep["values_on_krx_holidays"] == ["2026-09-24 추석 전날"]
    assert obs[0]["period_key"] == "20260921" and obs[0]["period_start"] == obs[0]["period_end"] == "2026-09-21"


def test_missing_trading_day_fails_but_last_day_lag_is_allowed():
    with pytest.raises(ValueError, match="거래일 값 누락"):
        norm(KTB, TRADING[:2] + TRADING[3:])           # 09-23 빠짐
    _, rep = norm(KTB, TRADING[:-1])                    # 10-02(마지막 거래일)만 빠짐 = 공표 지연
    assert rep["missing_last_day_allowed"] == ["2026-10-02"]


def test_weekend_and_unit_and_jump_are_rejected():
    with pytest.raises(ValueError, match="주말"):
        norm(KTB, TRADING + ["20260926"], end=date(2026, 10, 2))
    bad = raw(KTB, "20260921", "4.0") | {"UNIT_NAME": "%"}
    with pytest.raises(ValueError, match="단위"):
        c.normalize_market(KTB, [bad], date(2026, 9, 21), date(2026, 9, 21), CAL)
    with pytest.raises(ValueError, match="한도"):
        norm(KTB, TRADING, ["4.0", "4.0", "4.9", "4.9", "4.9", "4.9", "4.9", "4.9"], sanity=REG["sanity"]["KR_KTB_3Y"])


def test_service_window_matches_sync_function():
    assert c.one_year_window(date(2026, 12, 7)) == date(2025, 12, 8)   # (hi - interval '1 year') + 1
    assert c.one_year_window(date(2028, 2, 29)) == date(2027, 3, 1)


def test_registry_definitions_keep_data_analysis_shape():
    keys = {"series_id", "metric_code", "table_code", "cycle", "items", "item_names", "table_name", "unit", "type_code",
            "release_type_code", "origin_institution", "provider", "seasonal_adjustment", "price_basis", "comparison",
            "release_stage", "publication_time", "missing_policy", "official_release_source"}
    for d in REG["definitions"]:
        assert set(d) == keys and d["cycle"] == "D" and d["type_code"].startswith("MARKET_DATA.")


def test_publish_checks_receipt(monkeypatch):
    import sys
    import types
    batch = {"run_id": "r1", "start": "2025-12-08", "end": "2026-12-07", "observations": [{}, {}]}
    seen = {}

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            if params is None:
                seen["mig"] = sql
                return
            seen["sql"], seen["arg"] = sql, params[0]

        def fetchone(self):
            return [{"run_id": "r1", "observations": 2, "service_start": "2025-12-08", "service_end": "2026-12-07",
                     "pruned_versions": 1, "already_applied": False}]

    class Conn(Cur):
        def cursor(self):
            return Cur()

    fake = types.SimpleNamespace(connect=lambda url, connect_timeout: Conn(), Error=Exception)
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    monkeypatch.setenv("AIR_ECOS_DATABASE_URL", "postgresql://x")
    r = c.publish(batch)
    assert r["pruned_versions"] == 1 and "sync_ecos_observations" in seen["sql"] and '"run_id":"r1"' in seen["arg"]
    assert "MARKET_DATA.FX_RATE" in seen["mig"] and "on conflict" in seen["mig"] and "begin" not in seen["mig"].lower()
    batch["end"] = "2026-12-08"
    with pytest.raises(RuntimeError, match="영수증"):
        c.publish(batch)
    monkeypatch.delenv("AIR_ECOS_DATABASE_URL")
    with pytest.raises(ValueError, match="AIR_ECOS_DATABASE_URL"):
        c.publish(batch)
