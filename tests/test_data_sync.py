"""data_analysis 최신판에 맞춘 부분: 팀 이상치 판정, 업종 반응 정렬, 공시 게시 시각, 장중 판정 분담."""
import asyncio
import os
from datetime import date, datetime

os.environ.setdefault("DB_PATH", "test_air.db")

from app import briefing  # noqa: E402
from app.analysis import event_impact, team_anomaly  # noqa: E402
from app.clients import air_db, dart_web  # noqa: E402
from app.services.market import market  # noqa: E402
from app.services.realtime import Realtime  # noqa: E402
from tests.fixtures import install  # noqa: E402

TODAY = date.today()


def close_signal(code="000660", **kw):
    row = {"symbol": code, "signal_id": "s1", "trade_date": TODAY, "direction": "up", "signal_scope": "close",
           "bar_time": None, "z_score": 4.2, "raw_return": 0.068, "stock_return": 0.0658, "excess_return": 0.051,
           "index_code": "001", "index_return": 0.012, "beta": 0.9, "threshold_on": 3.5}
    return {**row, **kw}


def intraday_signal(code="000660", **kw):
    base = dict(signal_id="s2", signal_scope="intraday", bar_time="10:35", z_score=6.1,
                threshold_on=4.99, stock_return=0.041, excess_return=0.037)
    return close_signal(code, **{**base, **kw})


# ---------- 이상치: 데이터팀 판정이 정본 ----------
def test_anomaly_row_normalises_types():
    import datetime as dt
    r = air_db._anomaly_row({"symbol": "005930", "trade_date": TODAY, "signal_scope": None, "bar_time": dt.time(10, 35),
                             "z_score": "4.2", "raw_return": "0.01", "beta": None})
    assert r["signal_scope"] == "close" and r["bar_time"] == "10:35" and r["z_score"] == 4.2 and r["beta"] is None


def test_pick_prefers_today_close_then_latest_intraday_then_morning_past():
    rows = [intraday_signal(bar_time="10:35"), intraday_signal(signal_id="s3", bar_time="13:20"),
            close_signal(trade_date=date(2026, 1, 2))]
    assert team_anomaly.pick(rows, "000660", TODAY)["bar_time"] == "13:20"
    assert team_anomaly.pick(rows + [close_signal()], "000660", TODAY)["signal_scope"] == "close"
    past_only = [close_signal(trade_date=date(2026, 1, 2))]
    assert team_anomaly.pick(past_only, "000660", TODAY) is None
    assert team_anomaly.pick(past_only, "000660", TODAY, "morning")["trade_date"] == date(2026, 1, 2)


def test_team_speech_states_fact_not_cause():
    s = team_anomaly.speech(close_signal(), "SK하이닉스")
    assert "시장 흐름을 빼고 봐도" in s and "6.8% 올랐어요" in s
    assert not any(w in s for w in ("때문", "영향으로"))
    assert "10:35 기준으로" in team_anomaly.speech(intraday_signal(), "SK하이닉스")
    d = team_anomaly.display(intraday_signal(), "SK하이닉스")
    assert "β 0.90" in d and "기준 5.0" in d and "원인은 판정에 포함되지 않음" in d


def _with_team(monkeypatch, rows, covered=frozenset()):
    install(monkeypatch)

    async def sig(codes, days=3):
        return rows

    async def cov(codes):
        return set(covered)
    monkeypatch.setattr(market, "anomaly_signals", sig)
    monkeypatch.setattr(market, "intraday_covered", cov)


def test_briefing_uses_team_signal_over_local_rule(monkeypatch):
    _with_team(monkeypatch, [close_signal()])
    r = asyncio.run(briefing.build_briefing("demo", "close", mark=False))
    a = [i for i in r.items if i.kind == "anomaly" and i.data["code"] == "000660"][0]
    assert a.data["source"] == "team" and "시장 흐름을 빼고 봐도" in a.speech


def test_local_rule_is_fallback_without_team_data(monkeypatch):
    _with_team(monkeypatch, [])
    r = asyncio.run(briefing.build_briefing("demo", "close", mark=False))
    a = [i for i in r.items if i.kind == "anomaly" and i.data["code"] == "000660"][0]
    assert a.data["source"] == "local"


def test_covered_stock_during_session_has_no_local_alert(monkeypatch):
    _with_team(monkeypatch, [], covered={"000660"})
    monkeypatch.setattr(team_anomaly, "kr_session_open", lambda now: True)
    r = asyncio.run(briefing.build_briefing("demo", "lunch", mark=False))
    assert not any(i.kind == "anomaly" and i.data.get("code") == "000660" for i in r.items)


def test_intraday_team_signal_goes_to_alerts_not_briefing(monkeypatch):
    """장중(5분봉) 판정은 브리핑에 넣지 않고 실시간 알림으로만 (12-08 사용자 결정)."""
    _with_team(monkeypatch, [intraday_signal()])
    r = asyncio.run(briefing.build_briefing("demo", "close", mark=False))
    assert not any(i.kind == "anomaly" and i.data.get("source") == "team" for i in r.items)
    from app import storage
    storage.reset_delivered("demo")
    a = asyncio.run(briefing.build_alerts("demo", mark=False))
    assert any(x.data.get("scope") == "intraday" for x in a)


def test_alerts_carry_team_signal(monkeypatch):
    _with_team(monkeypatch, [intraday_signal()])
    from app import storage
    storage.reset_delivered("demo")
    a = asyncio.run(briefing.build_alerts("demo", mark=False))
    team = [x for x in a if x.data.get("source") == "team"]
    assert team and team[0].data["scope"] == "intraday" and team[0].data["bar_time"] == "10:35"


def test_realtime_skips_covered_and_publishes_team_signal_once():
    rt = Realtime()
    rt.names, rt.vol, rt.team_covered = {"000660": "SK하이닉스"}, {"000660": 1.0}, {"000660"}
    q = rt.subscribe()
    rt.on_tick({"code": "000660", "price": 1, "change_rate": 9.0, "time": "10:35:00"})
    events = [q.get_nowait() for _ in range(q.qsize())]
    assert [e for e, _ in events] == ["quote"]  # 자체 판정 알림 없음
    rt.on_team_signal(intraday_signal())
    rt.on_team_signal(intraday_signal())
    alerts = [d for e, d in (q.get_nowait() for _ in range(q.qsize())) if e == "alert"]
    assert len(alerts) == 1 and alerts[0]["source"] == "team"


# ---------- 업종 반응: data_analysis 정렬 규칙 ----------
def test_ranked_sorts_ready_by_reaction_not_stars_and_drops_low_sample():
    ev = {"impacts": [
        {"code": "a", "sector": "x", "stars": 3, "status": "ready", "samples": 12, "reaction": 1.3},
        {"code": "b", "sector": "y", "stars": 2, "status": "ready", "samples": 20, "reaction": 2.1},
        {"code": "c", "sector": "z", "stars": 3, "status": "research_prior", "samples": 0, "reaction": None},
        {"code": "d", "sector": "w", "stars": None, "status": "low_sample", "samples": 3, "reaction": 3.0},
        {"code": "e", "sector": "v", "stars": 3, "status": "ready", "samples": 5, "reaction": 4.0},  # 표본 부족
    ]}
    assert [i["code"] for i in event_impact.ranked(ev)] == ["b", "a", "c"]
    assert event_impact.pick(ev)["code"] == "b"


def test_reaction_wording_follows_star_thresholds():
    imp = {"sector": "증권", "samples": 12, "stars": 3}
    assert "1.3배 움직였어요" in event_impact.reaction_phrase({**imp, "reaction": 1.3}, "normal")
    assert "1.1" not in event_impact.reaction_phrase({**imp, "reaction": 1.15}, "normal")  # 1.2 미만은 '비슷'
    assert "확실히" not in event_impact.reaction_phrase({**imp, "reaction": 2.0}, "easy")


# ---------- 공시 게시 시각 (DART 웹) ----------
PAGE = """<span id="txtCB"> 2 </span> (2026년 12월 04일)
<tr><td> 18:21 </td><td>회사</td><td>t</td><td>x</td><td>2026.12.04</td><td></td><a id="r_20261204900834"></a></tr>
<tr><td> 07:30 </td><td>회사</td><td>t</td><td>x</td><td>2026.12.03</td><td></td><a id="r_20261203000123"></a></tr>"""


def test_dart_web_parse_and_rcept_no():
    total, times = dart_web.parse_page(PAGE, date(2026, 12, 4))
    assert total == 2 and times["20261204900834"] == datetime(2026, 12, 4, 18, 21)
    assert times["20261203000123"] == datetime(2026, 12, 4, 7, 30)  # 전날 접수 → 다음 날 07:30 게시
    assert dart_web.rcept_no("https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900834") == "20261204900834"


def test_dart_web_rejects_other_day_and_throttle_page():
    import pytest
    with pytest.raises(ValueError):
        dart_web.parse_page(PAGE, date(2026, 12, 5))
    with pytest.raises(dart_web.Throttled):
        dart_web.parse_page("<html></html>", date(2026, 12, 4))


def test_timed_disclosures_attach_posted_at(monkeypatch):
    install(monkeypatch)
    from app.config import settings
    from app.schemas import NewsItem
    monkeypatch.setattr(settings, "dart_web_time", True)

    async def discs(codes):
        return [NewsItem(code="000660", source="disclosure", title="단일판매ㆍ공급계약체결", published="20261204",
                         url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204900834")]

    async def times(day, corp):
        assert corp == "00164779"
        return {"20261204900834": datetime(2026, 12, 4, 18, 21)} if day == date(2026, 12, 4) else {}
    monkeypatch.setattr(market, "disclosures", discs)
    monkeypatch.setattr(market, "posted_times", times)
    import app.services.market as mk
    monkeypatch.setattr(mk, "_corp_codes", lambda: {"000660": "00164779"})
    out = asyncio.run(type(market).timed_disclosures(market, ["000660"]))  # install() 가 바꿔 끼운 것 말고 실제 메서드
    assert out[0].posted_at == "202612041821"


def test_index_for_picks_the_stocks_own_market(monkeypatch):
    install(monkeypatch)
    from app.schemas import IndexQuote

    async def kosdaq():
        return {"247540"}

    async def idx():
        return [IndexQuote(name="코스피", value=2500, change_rate=0.4), IndexQuote(name="코스닥", value=690, change_rate=-2.0)]
    monkeypatch.setattr(market, "kosdaq_codes", kosdaq)
    monkeypatch.setattr(market, "kr_indices", idx)
    real = type(market).index_for
    assert asyncio.run(real(market, "247540")).name == "코스닥"
    assert asyncio.run(real(market, "005930")).name == "코스피"
    assert asyncio.run(real(market, "NVDA")) is None

    async def none():
        return set()
    monkeypatch.setattr(market, "kosdaq_codes", none)  # 시장 구분을 못 받으면 코스피라고 넘겨짚지 않는다
    assert asyncio.run(real(market, "005930")) is None


def test_kiwoom_market_codes_reads_first_list(monkeypatch):
    from app.clients.kiwoom import KiwoomClient
    c = KiwoomClient("k", "s", True)

    async def post(path, api_id, body):
        assert (path, api_id, body) == ("/api/dostk/stkinfo", "ka10099", {"mrkt_tp": "10"})
        return {"return_code": 0, "list": [{"code": "247540", "name": "에코프로비엠"}, {"code": ""}]}
    monkeypatch.setattr(c, "_post", post)
    assert asyncio.run(c.market_codes("10")) == {"247540"}


def test_disclosure_reaction_rest_and_today_exclusion(monkeypatch):
    import httpx
    from app.clients import air_db

    def handler(req):
        if req.url.path.endswith("/disclosure_reaction_recent"):
            assert req.headers["Accept-Profile"] == "air"
            return httpx.Response(200, json=[
                {"effective_date": "2026-12-08", "ar1": 0.05, "overlapped": False, "n_total": 19},   # 오늘 것 → 뺀다
                {"effective_date": "2026-10-28", "ar1": 0.031, "overlapped": False, "n_total": 19},
                {"effective_date": "2026-07-24", "ar1": -0.012, "overlapped": True, "n_total": 19}])
        return httpx.Response(404, json={"message": "relation does not exist"})

    def client():
        return httpx.AsyncClient(base_url="https://x.supabase.co/rest/v1", transport=httpx.MockTransport(handler),
                                 headers={"Accept-Profile": "air"})
    monkeypatch.setattr(air_db, "_rest_client", client)
    monkeypatch.setattr(air_db, "_dr_denied", False)
    rows, total = asyncio.run(air_db.disclosure_history("", "000660", "잠정실적", date(2026, 12, 8)))
    assert total == 18 and [r["effective_date"] for r in rows] == [date(2026, 10, 28), date(2026, 7, 24)]
    assert rows[1]["overlapped"] is True
    assert asyncio.run(air_db.disclosure_cells("")) == []          # 표 없음(마이그레이션 전) → 빈 값
    assert air_db._dr_denied                                       # 한 번 알리고 다시 부르지 않는다


def test_kiwoom_index_daily_parses_ka20006(monkeypatch):
    from app.clients.kiwoom import KiwoomClient
    c = KiwoomClient("k", "s", True)

    async def post(path, api_id, body):
        assert (path, api_id, body["inds_cd"]) == ("/api/dostk/chart", "ka20006", "101")
        return {"return_code": 0, "inds_dt_pole_qry": [{"dt": "20261204", "cur_prc": "-71139"},
                                                       {"dt": "20261203", "cur_prc": "75613"}]}
    monkeypatch.setattr(c, "_post", post)
    assert asyncio.run(c.index_daily("101")) == [("20261203", 75613.0), ("20261204", 71139.0)]
