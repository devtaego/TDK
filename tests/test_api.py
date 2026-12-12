import os

os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["API_TOKEN"] = ""
os.environ["DB_PATH"] = "test_air.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.speech import krw, krw_approx, move  # noqa: E402
from tests.fixtures import install  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    from datetime import time
    from app.analysis import alert_budget
    monkeypatch.setattr(alert_budget, "RELEASE_AT", time(23, 59, 59))  # 실행 시각과 상관없이 '장중' 규칙으로 (14:30 뒤면 마지막 칸을 아끼지 않음)
    install(monkeypatch)  # 외부 API 대신 고정 데이터 사용 (앱 코드에는 목업이 없다)
    client.post("/v1/users/demo/reset-delivered")
    client.put("/v1/users/demo/settings", json={"mode": "normal"})
    yield


def test_health():
    r = client.get("/health").json()
    assert r["status"] == "ok" and r["sources"]["kiwoom"] == "off"  # 키가 없으면 호출하지 않는다


def test_speech_format():
    assert krw(71300) == "7만 1천300 원"
    assert krw(212000) == "21만 2천 원"
    assert krw_approx(1_234_567) == "약 123만 원"
    assert move(6.8) == "6.8% 올랐어요"


@pytest.mark.parametrize("slot", ["morning", "lunch", "close", "night", "weekend"])
def test_briefing_slots(slot):
    r = client.get("/v1/briefing", params={"slot": slot, "mark": False}).json()
    assert r["items"], slot
    assert r["script"].startswith("좋은 아침" if slot == "morning" else "키바의")
    scores = [i["score"] for i in r["items"]]
    assert scores == sorted(scores, reverse=True)


def test_overseas_item_from_index_etfs():
    r = client.get("/v1/briefing", params={"slot": "morning", "mark": False}).json()  # 해외 항목은 아침·밤 슬롯에만 나온다
    overseas = [i for i in r["items"] if i["kind"] == "overseas"]
    assert overseas and len(overseas[0]["data"]["indices"]) == 3  # 나스닥100·S&P500·다우 ETF 시세


def test_anomaly_detected_and_not_duplicated_with_impact():
    r = client.get("/v1/briefing", params={"slot": "close", "mark": False}).json()
    kinds = [(i["kind"], i["data"].get("code")) for i in r["items"]]
    assert ("anomaly", "000660") in kinds  # SK하이닉스 +6.8% → 이상 변동
    assert ("impact", "000660") not in kinds  # 같은 종목을 두 번 말하지 않음


def test_dedup_news_after_delivery():
    first = client.get("/v1/briefing", params={"slot": "close"}).json()
    disc_first = [i for i in first["items"] if i["kind"] == "disclosure"]
    assert disc_first
    second = client.get("/v1/briefing", params={"slot": "close"}).json()
    keys_second = {i["key"] for i in second["items"]}
    assert not any(d["key"] in keys_second for d in disc_first)
    anomaly = [i for i in second["items"] if i["kind"] == "anomaly"][0]
    assert anomaly["speech"].startswith("앞서 알려드린 대로")


def test_modes_change_wording():
    texts = {}
    for mode in ["easy", "normal", "investor"]:
        client.put("/v1/users/demo/settings", json={"mode": mode})
        r = client.get("/v1/briefing", params={"slot": "close", "mark": False}).json()
        texts[mode] = r["script"]
    assert len(set(texts.values())) == 3
    assert "변동성 대비" in texts["investor"]


def test_alerts():
    a = client.get("/v1/alerts").json()["alerts"]
    assert [x["kind"] for x in a] == ["anomaly"]
    # 마지막 칸은 더 큰 변동을 위해 아껴 둬서, 덜 중요한 공시는 알림 대신 다음 브리핑으로 간다
    assert client.get("/v1/alerts").json()["alerts"] == []  # 한 번 알린 건 다시 안 알림
    b = client.get("/v1/briefing", params={"slot": "lunch"}).json()
    assert any(i["kind"] == "disclosure" and "NAVER" in i["speech"] for i in b["items"])


def test_alerts_daily_cap():
    client.put("/v1/users/demo/settings", json={"mode": "normal", "alerts_daily_max": 1})
    a = client.get("/v1/alerts").json()["alerts"]
    assert len(a) == 1 and a[0]["kind"] == "anomaly"  # 가장 중요한 것 하나만
    assert client.get("/v1/alerts").json()["alerts"] == []  # 예산을 다 써서 더는 안 옴
    from app import storage
    assert storage.claim_push("demo", "live:000660:x:up", 1) is False  # 실시간 알림도 같은 예산
    assert storage.claim_push("demo", a[0]["key"], 1) is True  # 이미 보낸 건 다시 보여줄 수 있음


@pytest.mark.parametrize("msg,expect", [
    ("삼성전자 지금 얼마야", "7만 1천300 원"),
    ("하이닉스 왜 올랐어", "공급계약체결 공시 영향으로 보여요"),  # '왜'는 원인 설명으로 답한다
    ("하이닉스 뉴스 있어?", "SK하이닉스 최신 소식"),
    ("네이버 공시 있어?", "타법인주식"),
    ("내 수익률 어때", "지금 계좌는"),
    ("내 종목 어때?", "지금 계좌는"),  # 앱 홈의 제안 문구
    ("미국 증시 어땠어", "나스닥100"),
])
def test_chat_rule_based(msg, expect):
    r = client.post("/v1/chat", json={"message": msg}).json()
    assert expect in r["reply"], r["reply"]


def test_chat_end_and_order_guard():
    r = client.post("/v1/chat", json={"message": "그만할게"}).json()
    assert r["end_conversation"] is True
    r = client.post("/v1/chat", json={"message": "삼성전자 10주 사줘"}).json()
    assert "주문" in r["reply"] and r["end_conversation"] is False


def test_auth_when_token_set(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "api_token", "secret")
    assert client.get("/v1/portfolio").status_code == 401
    assert client.get("/v1/portfolio", headers={"Authorization": "Bearer secret"}).status_code == 200


def test_app_served():
    assert client.get("/", follow_redirects=False).headers["location"] == "/app/voice/"
    assert client.get("/?token=abc", follow_redirects=False).headers["location"] == "/app/voice/?token=abc"
    assert client.get("/app/", follow_redirects=False).headers["location"] == "/app/voice/"
    assert "KIBA" in client.get("/app/voice/").text
    assert client.get("/apple-touch-icon.png").headers["content-type"] == "image/png"
    assert client.get("/mascot/rig.json").json()["poses"]["thumbs"]["eyes"]


def test_advice_question_gets_no_recommendation():
    """'사도 돼?'·'팔까?' 같은 매매 판단 질문은 추천 없이 정보만 안내 (CLAUDE.md: 투자 추천·예측 금지)."""
    import asyncio
    from app.chat import rule_based
    for q in ["삼성전자 사도 돼?", "지금 팔까?"]:
        r, _ = asyncio.run(rule_based(q, "normal"))
        assert r.startswith("사고팔지는 직접 판단하셔야 해요")
    for q in ["하이닉스 오를까?", "삼성전자 내일 오를까"]:  # 예측 질문은 '알 수 없어요'로
        r, _ = asyncio.run(rule_based(q, "normal"))
        assert r.startswith("앞으로의 주가는 키바도 알 수 없어요")


def test_alert_list_includes_live_anomalies():
    """실시간으로 잡은 오늘 이상 변동은 알림 목록(mark=false)에도 남는다."""
    from datetime import date
    from app.main import merge_live_alerts
    live = [{"code": "008930", "name": "한미사이언스", "change_rate": -8.2, "z": -2.5, "speech": "한미사이언스가 크게 내렸어요.", "date": date.today().isoformat()},
            {"code": "005930", "name": "삼성전자", "change_rate": 3.0, "z": 2.1, "speech": "x", "date": "2000-01-01"}]
    out = merge_live_alerts([], live)
    assert [i.data["code"] for i in out] == ["008930"]
    assert out[0].kind == "anomaly" and "-8.2%" in out[0].title


def test_chat_returns_screen_view_for_price_and_portfolio():
    r = client.post("/v1/chat", json={"user_id": "viewtest", "message": "삼성전자 얼마야"}).json()
    v = r["view"]
    assert v["kind"] == "quote" and v["name"] == "삼성전자" and v["price"] > 0 and "chg" in v
    r = client.post("/v1/chat", json={"user_id": "viewtest", "message": "내 수익률 어때"}).json()
    v = r["view"]
    assert v and v["kind"] == "pf" and v["rows"] and v["total"] > 0
    prs = [x["pr"] for x in v["rows"]]
    assert prs == sorted(prs, reverse=True)
    assert client.post("/v1/chat", json={"user_id": "viewtest", "message": "그만할게"}).json().get("view") is None


def test_diag_masks_heard_text(caplog):
    import logging
    with caplog.at_level(logging.WARNING, logger="kiba.diag"):
        r = client.post("/v1/diag", json={"m": "ns final 수업 중입니다"}, )
    if r.status_code == 200:
        assert "수업" not in caplog.text and "[6자]" in caplog.text


def test_diag_masks_latin_heard_text(caplog):
    import logging
    with caplog.at_level(logging.WARNING, logger="kiba.diag"):
        client.post("/v1/diag", json={"m": "ns final 시험 문장 test A"})
        client.post("/v1/diag", json={"m": "ns state listening"})
    assert "test" not in caplog.text and "ns final [" in caplog.text and "ns state listening" in caplog.text


def test_log_redacts_api_keys(caplog):
    import logging
    with caplog.at_level(logging.WARNING):
        logging.getLogger("x").warning("실패: %s", "https://api.stlouisfed.org/x?series_id=A&api_key=SECRET123&file_type=json")
    assert "SECRET123" not in caplog.text and "api_key=***" in caplog.text


def test_news_filter_drops_forecast_and_unrelated():
    from app.services.market import news_ok
    assert news_ok("삼성전자, 3분기 실적 발표", "005930", "삼성전자")
    assert not news_ok("삼성전자 목표가 상향…투자의견 매수", "005930", "삼성전자")
    assert not news_ok("코스피 마감 시황", "005930", "삼성전자")
    assert not news_ok("메타버스 관련주 급등", "META", "메타")


def test_health_has_ui_version_and_html_no_cache():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert len(c.get("/health").json()["ui"]) == 10
    r = c.get("/app/voice/index.html")
    assert r.status_code == 200 and r.headers.get("cache-control") == "no-cache"


def test_resolve_english_transcript(monkeypatch):
    from app.services import market as mk
    from app.clients.dart import eng_norm
    assert eng_norm("CONTENTREE JOONGANG CORP.") == "contentreejoongang"
    monkeypatch.setattr(mk, "_eng", {"contentreejoongang": "036420", "samsungelectronics": "005930"})
    monkeypatch.setattr(mk.settings, "dart_api_key", "x", raising=False)
    monkeypatch.setattr(type(mk.settings), "dart_enabled", property(lambda s: True), raising=False)
    assert mk.market._resolve_eng("Contentree 중앙 3주 사줘") == "036420"
    assert mk.market._resolve_eng("삼성전자 얼마야") is None


def test_preferred_stock_never_falls_back_to_common():
    from app.services import market as mk
    names = {"삼성전자": "005930", "LG": "003550", "LG화학": "051910", "LG화학우": "051915", "KODEX 200": "069500", "타이거일렉": "219130", "TIGER 미국S&P500": "360750"}
    assert mk._find("lg화학우세주사줘", names, "LG화학우 세 주 사줘") == "051915"
    assert mk._find("삼성전자우세주사줘", names, "삼성전자우 세 주 사줘") == ""
    assert mk._find(mk._etf_spoken("코덱스 200 세 주").replace(" ", "").lower(), names) == "069500"
    assert mk._find(mk._etf_spoken("타이거 미국 에스앤피500").replace(" ", "").lower(), names) == "360750"


def test_ohlc_week_month_grouping(monkeypatch):
    import asyncio
    from app.services.market import market
    rows = [["20261201", 100, 110, 90, 105, 10], ["20261202", 105, 120, 100, 115, 20], ["20261208", 115, 118, 108, 110, 5], ["20270104", 110, 112, 100, 101, 7]]

    async def fake(key, ttl, real, default):
        return rows
    monkeypatch.setattr(market, "_cached", fake)
    w = asyncio.run(market.ohlc("005930", "w"))
    assert w[0] == ["20261202", 100, 120, 90, 115, 30] and len(w) == 3
    m = asyncio.run(market.ohlc("005930", "m"))
    assert m[0] == ["20261208", 100, 120, 90, 110, 35] and len(m) == 2


def test_chat_mode_once_override():
    from app.chat import portfolio_detail  # noqa: F401  (설명 방식이 실제로 다른 문장을 만드는지는 test_chat에서 봄)
    a = client.post("/v1/chat", json={"message": "내 수익률 어때", "mode": "easy", "device": "mode_t1"})
    assert a.status_code == 200, a.text
    assert client.post("/v1/chat", json={"message": "안녕", "mode": "bogus"}).status_code == 422


def test_briefing_watch_card(monkeypatch):
    import asyncio
    from app import briefing, storage
    from app.schemas import Quote
    from app.services.market import market
    s = storage.get_settings("wtest"); s.watchlist = ["035720", "012450"]; storage.save_settings("wtest", s)
    qs = {"035720": Quote(code="035720", name="카카오", price=40000, change_rate=1.2), "012450": Quote(code="012450", name="한화에어로스페이스", price=900000, change_rate=-3.5)}

    async def q(code):
        return qs.get(code)
    monkeypatch.setattr(market, "quote", q)
    r = asyncio.run(briefing.build_briefing("wtest", "close", mark=False))
    w = [i for i in r.items if i.kind == "watch"]
    assert w and "카카오" in w[0].speech and "한화에어로스페이스" in w[0].speech


def test_order_pin_flow(monkeypatch):
    from app import main, storage
    from app.config import settings
    store = {}
    monkeypatch.setattr(storage, "kv_get", lambda k: store.get(k))
    monkeypatch.setattr(storage, "kv_set", lambda k, v: store.__setitem__(k, v))
    main._PIN.update(fails=0, lock_until=0.0, tokens={})
    st = client.get("/v1/order/pin").json()
    assert st["set"] and st["default"]
    assert "0000" not in store["order_pin"]  # 해시만 저장
    assert client.post("/v1/order/pin", json={"pin": "12a4"}).status_code == 422
    assert client.post("/v1/order/pin", json={"pin": "0000"}).status_code == 200  # 기본 0000
    assert client.post("/v1/order/pin", json={"pin": "0000", "new_pin": "1234"}).status_code == 200
    assert client.get("/v1/order/pin").json()["default"] is False
    for i in range(4):
        assert client.post("/v1/order/pin", json={"pin": "0000"}).status_code == 403
    assert client.post("/v1/order/pin", json={"pin": "0000"}).status_code == 423
    assert client.post("/v1/order/pin", json={"pin": "1234"}).status_code == 423  # 잠금 중엔 맞아도 거절
    assert not main._order_token_ok(next(iter(main._PIN["tokens"]), "x"))  # 잠기면 토큰도 무효
    assert client.post("/v1/admin/order-unlock").json()["ok"]
    tok = client.post("/v1/order/pin", json={"pin": "1234"}).json()["token"]
    assert main._order_token_ok(tok) and not main._order_token_ok("nope")
    monkeypatch.setattr(type(settings), "order_ready", property(lambda self: True))
    assert client.post("/v1/order", json={"code": "005930", "side": "buy", "qty": 1}).status_code == 403


def test_admin_pin_reset(monkeypatch):
    from app import main, storage
    store = {}
    monkeypatch.setattr(storage, "kv_get", lambda k: store.get(k))
    monkeypatch.setattr(storage, "kv_set", lambda k, v: store.__setitem__(k, v))
    main._PIN.update(fails=0, lock_until=0.0, tokens={})
    client.post("/v1/order/pin", json={"pin": "0000", "new_pin": "4321"})
    assert client.post("/v1/order/pin", json={"pin": "0000"}).status_code == 403
    assert client.post("/v1/admin/order-pin-reset").json()["ok"]
    assert client.post("/v1/order/pin", json={"pin": "0000"}).status_code == 200


def test_fx_cross_math(monkeypatch):
    import asyncio
    from app.clients import index_fred
    from app.schemas import IndexQuote
    vals = {"DEXKOUS": IndexQuote(name="k", value=1400.0, change_rate=0.0), "DEXJPUS": IndexQuote(name="j", value=140.0, change_rate=0.0),
            "DEXUSEU": IndexQuote(name="e", value=1.1, change_rate=0.0)}
    async def fake(name, sid, key):
        return vals[sid]
    monkeypatch.setattr(index_fred, "fetch_index", fake)
    jp = asyncio.run(index_fred.fetch_cross("jpy", "k"))
    eu = asyncio.run(index_fred.fetch_cross("eur", "k"))
    assert round(jp.value, 1) == 1000.0 and round(eu.value, 1) == 1540.0 and abs(jp.change_rate) < 1e-9


def test_guest_token_read_only(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "api_token", "owner")
    monkeypatch.setattr(settings, "guest_token", "guest")
    g = {"Authorization": "Bearer guest"}
    assert client.post("/v1/chat", json={"user_id": "demo", "message": "삼성전자 얼마야"}, headers=g).status_code == 200
    assert client.post("/v1/order", json={"code": "005930", "side": "buy", "qty": 1}, headers=g).status_code == 403
    assert client.post("/v1/order/pin", json={"pin": "0000"}, headers=g).status_code == 403
    assert client.post("/v1/admin/order-unlock", headers=g).status_code == 403
    assert client.put("/v1/users/demo/settings", json={}, headers=g).status_code == 403
    assert client.post("/v1/chat", json={"user_id": "demo", "message": "hi"}, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_diag_device_tag(caplog):
    """아이폰 두 대 로그 구분: 앱 판·기기 id를 줄 끝에 (12/10). 이상한 글자는 거절."""
    import logging
    with caplog.at_level(logging.WARNING, logger="kiba.diag"):
        client.post("/v1/diag", json={"m": "ns state listening", "d": "a13 ab12"})
    assert "ns state listening {a13 ab12}" in caplog.text
    assert client.post("/v1/diag", json={"m": "x", "d": "<script>"}).status_code == 422
