"""팀 AIR DB를 Supabase REST로 읽을 때도 SQL 경로와 같은 모양으로 돌려주는지. GET만 쓰는지."""
import asyncio
import os
from datetime import date

import httpx

os.environ.setdefault("DB_PATH", "test_air.db")

from app.clients import supabase  # noqa: E402

V1, V1_OLD, V2 = "v1", "v1-old", "v2"
TABLES = {
    "event_versions": [
        {"event_version_id": V1, "event_id": "e1", "revision_no": 2, "title": "한국은행 기준금리 결정 (2027-01-14)",
         "type_code": "MONETARY_POLICY.RATE_DECISION", "scheduled_date": "2027-01-14", "announced_date": None},
        {"event_version_id": V1_OLD, "event_id": "e1", "revision_no": 1, "title": "옛 버전",
         "type_code": "MONETARY_POLICY.RATE_DECISION", "scheduled_date": "2027-01-13", "announced_date": None},
        {"event_version_id": V2, "event_id": "e2", "revision_no": 1, "title": "미국 고용",
         "type_code": "MACRO_RELEASE.US", "scheduled_date": "2027-01-10", "announced_date": None},
    ],
    "events": [{"event_id": "e1", "case_key": "KR:BOK:RATE_DECISION:2027-01-14", "merged_into_event_id": None},
               {"event_id": "e2", "case_key": "US:BLS:NFP:2027-01-10", "merged_into_event_id": None}],
    "instruments": [{"instrument_id": "i1", "symbol": "039490"}],
    "event_instrument_impacts": [{"event_version_id": V1, "instrument_id": "i1", "impact_score": 3,
                                  "impact_basis": "sector", "profile_id": "p1"}],
    "instrument_classifications": [{"instrument_id": "i1", "entity_id": "s1"}],
    "entities": [{"entity_id": "s1", "name": "증권 (거래소)"}],
    "event_sector_impact_profiles": [{"profile_id": "p1", "estimate_status": "ready", "sample_count": 12,
                                      "relative_reaction": 2.83, "mean_signed_car_bps": 99.8}],
    "economic_observations": [{"period_end": "2026-12-05", "value": 2.5}, {"period_end": "2026-11-28", "value": 2.5},
                              {"period_end": "2026-10-01", "value": 2.75}],
}


def _install(monkeypatch, methods, denied=()):
    def handler(req: httpx.Request):
        methods.append(req.method)
        table = req.url.path.rsplit("/", 1)[-1]
        if table in denied:
            return httpx.Response(403, json={"code": "42501"})
        rows = TABLES.get(table, [])
        if table == "event_sector_impact_profiles" and "variant_key" in req.url.params:  # 달력 중요도 (family 별 1행)
            fam = req.url.params["variant_key"][len("like."):].split("|")[0]
            cal = {"RATE": 3, "CPI": 3, "BOP": 2, "GNI": 3}
            rows = [{"calendar_stars": cal[fam], "calendar_is_proxy": fam == "GNI"}] if fam in cal else []
        if table == "event_versions" and req.url.params.get("stage") == "eq.scheduled":
            rows = [r for r in rows if r["event_version_id"] != V1_OLD] + [r for r in rows if r["event_version_id"] == V1_OLD]
        return httpx.Response(200, json=rows)

    monkeypatch.setattr(supabase, "_rest_client", lambda: httpx.AsyncClient(
        base_url="https://x.supabase.co/rest/v1", transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(supabase, "_anomaly_denied", False)


def test_rest_upcoming_keeps_latest_kr_version_with_sector(monkeypatch):
    methods = []
    _install(monkeypatch, methods)
    evs = asyncio.run(supabase.upcoming_events(["039490"], date(2027, 1, 1), date(2027, 1, 31)))
    assert [e["title"] for e in evs] == ["한국은행 기준금리 결정"]  # 옛 버전, 미국 일정 제외
    imp = evs[0]["impacts"][0]
    assert imp["code"] == "039490" and imp["sector"] == "증권" and imp["reaction"] == 2.83
    assert evs[0]["family"] == "RATE" and evs[0]["calendar_stars"] == 3 and evs[0]["calendar_is_proxy"] is False
    assert set(methods) == {"GET"}


def _with_kind_events(monkeypatch):
    """KIND 공시 일정 2건: 내 종목(039490) 주총 1건, 남의 종목 유상증자 1건."""
    t = {k: list(v) for k, v in TABLES.items()}
    t["event_versions"] += [
        {"event_version_id": "k1", "event_id": "ek1", "revision_no": 1, "title": "키움증권 정기주주총회 (2027-01-20)",
         "type_code": "GOVERNANCE.MEETING_VOTE", "scheduled_date": "2027-01-20", "announced_date": None},
        {"event_version_id": "k2", "event_id": "ek2", "revision_no": 1, "title": "남의회사 유상증자 납입일 (2027-01-12)",
         "type_code": "CAPITAL.EQUITY_ISSUE", "scheduled_date": "2027-01-12", "announced_date": None},
    ]
    t["events"] += [{"event_id": "ek1", "case_key": "KR:KIND:20261201000123:MEETING", "merged_into_event_id": None},
                    {"event_id": "ek2", "case_key": "KR:KIND:20261202000456:PAYMENT", "merged_into_event_id": None}]
    # 남의 종목(i9)은 instrument_id 조건으로 걸러져 응답에 없다 (PostgREST 가 거른 결과를 흉내)
    t["event_targets"] = [{"event_version_id": "k1", "instrument_id": "i1"}]
    monkeypatch.setitem(globals(), "TABLES", t)


def test_rest_upcoming_keeps_only_my_issuer_events(monkeypatch):
    methods = []
    _with_kind_events(monkeypatch)
    _install(monkeypatch, methods)
    evs = asyncio.run(supabase.upcoming_events(["039490"], date(2027, 1, 1), date(2027, 1, 31)))
    by = {e["case_key"]: e for e in evs}
    assert "KR:KIND:20261202000456:PAYMENT" not in by  # 남의 종목 일정은 말하지 않는다
    mine = by["KR:KIND:20261201000123:MEETING"]
    assert mine["title"] == "키움증권 정기주주총회" and mine["targets"] == ["039490"] and mine["impacts"] == []
    assert by["KR:BOK:RATE_DECISION:2027-01-14"]["targets"] == []
    assert set(methods) == {"GET"}


def test_rest_upcoming_without_holdings_drops_issuer_events(monkeypatch):
    _with_kind_events(monkeypatch)
    _install(monkeypatch, [])
    evs = asyncio.run(supabase.upcoming_events([], date(2027, 1, 1), date(2027, 1, 31)))
    assert [e["title"] for e in evs] == ["한국은행 기준금리 결정"]


def test_scheduled_events_backend_shape_only_my_issuer_events(monkeypatch):
    """backend 에서 가져온 scheduled_events: [(날짜, 제목)], 국내만, 공시 일정은 내 종목 것만."""
    _with_kind_events(monkeypatch)
    _install(monkeypatch, [])
    mine = asyncio.run(supabase.scheduled_events(date(2027, 1, 1), date(2027, 1, 31), ["039490"]))
    assert mine == [(date(2027, 1, 14), "한국은행 기준금리 결정"), (date(2027, 1, 20), "키움증권 정기주주총회")]
    # 보유 종목을 안 주면 공시 일정은 없다 (미국 일정·옛 리비전도 없다)
    assert asyncio.run(supabase.scheduled_events(date(2027, 1, 1), date(2027, 1, 31))) == [
        (date(2027, 1, 14), "한국은행 기준금리 결정")]


def test_scheduled_events_drops_rescheduled_old_date(monkeypatch):
    """마이그레이션 27: 날짜가 바뀌면 옛 날짜에 withdrawn 리비전이 올라온다 → 옛 날짜는 안 읽힌다."""
    _with_kind_events(monkeypatch)
    TABLES["event_versions"].append(
        {"event_version_id": "k1w", "event_id": "ek1", "revision_no": 2, "title": "키움증권 정기주주총회 (2027-01-20)",
         "type_code": "GOVERNANCE.MEETING_VOTE", "scheduled_date": "2027-01-20", "announced_date": None})
    _install(monkeypatch, [])
    got = asyncio.run(supabase.scheduled_events(date(2027, 1, 1), date(2027, 1, 31), ["039490"]))
    assert all("주주총회" not in t for _, t in got)


def test_rest_base_rate_matches_sql_shape(monkeypatch):
    _install(monkeypatch, [])
    b = asyncio.run(supabase.base_rate())
    assert b == {"rate": 2.5, "asof": date(2026, 12, 5), "before": 2.75, "since": date(2026, 11, 28)}


def test_rest_anomalies_without_grant_is_empty_not_error(monkeypatch):
    methods = []
    _install(monkeypatch, methods, denied={"anomaly_signals"})
    assert asyncio.run(supabase.anomalies(["039490"], date(2026, 12, 1))) == []
    assert asyncio.run(supabase.anomalies(["039490"], date(2026, 12, 1))) == []  # 두 번째는 묻지도 않는다
    assert methods.count("GET") == 2 and set(methods) == {"GET"}
