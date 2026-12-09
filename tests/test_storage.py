import httpx
import pytest
from fastapi.testclient import TestClient

from app import storage
from app.config import settings
from app.main import app
from app.storage import DEMO_ID, _uid

from . import fixtures


def test_demo_user_maps_to_supabase_uuid(monkeypatch):
    monkeypatch.setattr(settings, "supabase_demo_user_id", "94ebb499-6e50-45d7-83cc-71bf8e04213c")
    assert _uid(DEMO_ID) == "94ebb499-6e50-45d7-83cc-71bf8e04213c"
    assert _uid("other-user") == "other-user"


@pytest.fixture
def broken_store(monkeypatch):
    fixtures.install(monkeypatch)

    def fail(*_args):
        raise httpx.ConnectError("down")

    for name in ("get_settings", "save_settings", "delivered_keys", "mark_delivered"):
        monkeypatch.setattr(storage, name, fail)
        fail.__name__ = name


def test_store_failure_keeps_voice_but_not_settings(broken_store):
    c = TestClient(app)
    assert "삼성전자" in c.post("/v1/chat", json={"message": "삼성전자 얼마야"}).json()["reply"]
    assert c.get("/v1/briefing?slot=lunch").json()["items"]
    # 설정은 기본값을 저장값처럼 보여주면 안 되고, 알림은 꺼둔 사람에게 가면 안 된다
    assert c.get("/v1/users/demo/settings").status_code == 503
    assert c.get("/v1/alerts").status_code == 503


def test_supabase_requests(monkeypatch):
    seen = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append((r.method, r.url.path, r.url.params.get("on_conflict"), r.headers.get("prefer")))
        return httpx.Response(200, json=[{"item_key": "a", "data": {"mode": "easy"}}])

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    for key, value in (("supabase_url", "https://sb.test"), ("supabase_key", "k"), ("supabase_demo_user_id", "u")):
        monkeypatch.setattr(settings, key, value)
    assert storage.get_settings(DEMO_ID).mode == "easy"
    storage.save_settings(DEMO_ID, storage.UserSettings())
    assert storage.delivered_keys(DEMO_ID) == {"a"}
    storage.mark_delivered(DEMO_ID, ["a"])
    storage.reset_delivered(DEMO_ID)
    merge = "resolution=merge-duplicates"
    assert seen == [
        ("GET", "/rest/v1/user_settings", None, None), ("POST", "/rest/v1/user_settings", "user_id", merge),
        ("GET", "/rest/v1/delivered_items", None, None),
        ("POST", "/rest/v1/delivered_items", "user_id,item_key", merge),
        ("DELETE", "/rest/v1/delivered_items", None, None),
    ]


def test_memory_covers_long_holidays():
    """기억은 공시 조회 범위(직전 거래일부터)를 늘 덮는다. 평소엔 4일."""
    from datetime import datetime, timedelta, timezone
    kst = timezone(timedelta(hours=9))
    # 2026 추석: 9-23(수) 다음 거래일이 9-28(월). 고정 4일이면 9-24 부터라 9-23 공시 알림을 잊는다
    now = datetime(2026, 9, 28, 8, 0, tzinfo=kst)
    assert storage.memory_since(now) == datetime(2026, 9, 23, 0, 0, tzinfo=kst)
    # 평소 화요일: 직전 거래일(월) 0시보다 4일 전이 이르므로 4일
    now = datetime(2026, 12, 8, 8, 0, tzinfo=kst)
    assert storage.memory_since(now) == now - timedelta(days=4)
