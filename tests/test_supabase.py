import asyncio
from datetime import date

from app.clients.supabase import impacts_for, sector_name


TABLES = {
    "event_versions": [
        # a: 국제수지가 발표돼서 최신 리비전이 announced → 빠진다 (stage=scheduled 조회에는 r1 만 나온다)
        {"event_version_id": "a1", "event_id": "a", "revision_no": 1, "title": "국제수지", "scheduled_date": "2027-01-08"},
        {"event_version_id": "b1", "event_id": "b", "revision_no": 1, "title": "금통위 (2027-01-14)", "scheduled_date": "2027-01-14"},
        {"event_version_id": "k1", "event_id": "k", "revision_no": 1, "title": "키움증권 유상증자 납입일 (2027-01-12)",
         "scheduled_date": "2027-01-12"},
        {"event_version_id": "o1", "event_id": "o", "revision_no": 1, "title": "남의회사 정기주주총회", "scheduled_date": "2027-01-13"},
        {"event_version_id": "u1", "event_id": "u", "revision_no": 1, "title": "미국 고용", "scheduled_date": "2027-01-09"},
    ],
    "revisions": [{"event_id": "a", "revision_no": 2}, {"event_id": "a", "revision_no": 1}, {"event_id": "b", "revision_no": 1},
                  {"event_id": "k", "revision_no": 1}, {"event_id": "o", "revision_no": 1}, {"event_id": "u", "revision_no": 1}],
    "events": [{"event_id": "a", "case_key": "KR:BOK:BOP:2026-11", "merged_into_event_id": None},
               {"event_id": "b", "case_key": "KR:BOK:RATE_DECISION:2027-01-14", "merged_into_event_id": None},
               {"event_id": "k", "case_key": "KR:KIND:20261201000123:payment_date", "merged_into_event_id": None},
               {"event_id": "o", "case_key": "KR:KIND:20261202000456:meeting_date", "merged_into_event_id": None},
               {"event_id": "u", "case_key": "US:BLS:NFP:2027-01-09", "merged_into_event_id": None}],
    "instruments": [{"instrument_id": "i1", "symbol": "039490"}],
    "event_targets": [{"event_version_id": "k1", "instrument_id": "i1"}],  # PostgREST 가 내 종목(i1)으로 거른 결과
}


def _install(monkeypatch):
    import httpx
    from app.clients import supabase
    from app.config import settings

    def handler(req: httpx.Request):
        assert req.method == "GET"
        table = req.url.path.rsplit("/", 1)[-1]
        if table == "event_versions" and "stage" not in req.url.params:
            return httpx.Response(200, json=TABLES["revisions"])
        return httpx.Response(200, json=TABLES[table])

    real = httpx.AsyncClient
    monkeypatch.setattr(supabase.httpx, "AsyncClient", lambda **kw: real(base_url="https://x.test/rest/v1",
                                                                         transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(type(settings), "supabase_http", property(lambda s: {}))
    return supabase


def test_scheduled_events_latest_revision_kr_only_and_my_issuer_events(monkeypatch):
    """briefing 브랜치와 같은 규칙 (2026-12-09): 최신 리비전만, 국내만, 종목 공시 일정은 내 종목 것만."""
    supabase = _install(monkeypatch)
    start, end = date(2027, 1, 1), date(2027, 1, 31)
    assert asyncio.run(supabase.scheduled_events(start, end)) == [(date(2027, 1, 14), "금통위")]
    assert asyncio.run(supabase.scheduled_events(start, end, ["039490"])) == [
        (date(2027, 1, 12), "키움증권 유상증자 납입일"), (date(2027, 1, 14), "금통위")]
    rows = asyncio.run(supabase.scheduled_rows(start, end, ["039490"]))
    assert rows[0]["codes"] == ["039490"] and rows[1]["codes"] == []  # 공시 일정에 걸린 내 종목
    assert supabase.family_of("KR:BOK:RATE_DECISION:2027-01-14") == "RATE" and supabase.family_of("KR:KIND:x") is None


def test_nothing_is_read_without_supabase_key():
    # conftest가 supabase_key를 비우므로 실제 DB를 부르지 않는다
    assert asyncio.run(impacts_for("005930")) == []
    assert asyncio.run(sector_name("005930")) is None


def test_market_rates_read_fx_and_ktb(monkeypatch):
    """환율·국고채 3년·10년도 읽는다 (2026-12-09). 계열마다 최신 1행, 값 없는 계열은 뺀다."""
    import httpx
    from app.clients import supabase
    from app.config import settings
    seen = []

    def handler(req: httpx.Request):
        sid = req.url.params["series_id"][len("eq."):]
        seen.append((req.method, req.url.path.rsplit("/", 1)[-1], sid))
        val = {"KR_USDKRW_CLOSE": 1432.5, "KR_KTB_3Y": 2.91}.get(sid)
        return httpx.Response(200, json=[{"value": val, "period_end": "2026-12-08"}] if val else [])

    real = httpx.AsyncClient
    monkeypatch.setattr(supabase.httpx, "AsyncClient", lambda **kw: real(base_url="https://x.test/rest/v1",
                                                                         transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(type(settings), "supabase_http", property(lambda s: {}))
    rates = asyncio.run(supabase.latest_market_rates())
    assert rates == [("원·달러 환율", 1432.5, "KRW"), ("국고채 3년", 2.91, "%")]
    assert {s[:2] for s in seen} == {("GET", "economic_observations")}
    assert [s[2] for s in seen] == ["KR_USDKRW_CLOSE", "KR_KTB_3Y", "KR_KTB_10Y"]


def test_market_rates_speech():
    from app.speech import market_rates_speech
    assert market_rates_speech([("원·달러 환율", 1432.5, "KRW"), ("국고채 10년", 3.2, "%")]) ==         "원·달러 환율 1,432.5원, 국고채 10년 3.2%"


def test_close_judgment_reads_runs_and_holds(monkeypatch):
    """마이그레이션 31: 실행 기록이 있으면 보류 종목까지, 표가 없으면(404) None."""
    import httpx
    from app.clients import supabase
    real = httpx.AsyncClient
    state = {"code": 200}

    def handler(req):
        if state["code"] != 200:
            return httpx.Response(state["code"], json={})
        if req.url.path.endswith("/anomaly_runs"):
            return httpx.Response(200, json=[{"param_version": "pv"}])
        return httpx.Response(200, json=[{"symbol": "0220W0", "reason": "short_history"}])
    monkeypatch.setattr(supabase.httpx, "AsyncClient", lambda **kw: real(base_url="https://x.test/rest/v1",
                                                                         transport=httpx.MockTransport(handler)))
    assert asyncio.run(supabase.close_judgment(date(2026, 12, 9))) == {"ran": True, "holds": {"0220W0": "short_history"}}
    state["code"] = 404
    assert asyncio.run(supabase.close_judgment(date(2026, 12, 9))) is None
