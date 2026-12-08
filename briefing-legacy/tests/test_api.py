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


def test_alerts(monkeypatch):
    # 하루 알림 상한(기본 2개)을 중요한 것부터 쓴다. 2026-12-08 에 alert_budget.py 를 지우면서
    # '마지막 칸 아껴두기' 규칙은 빠졌다 — 지금은 순서대로 칸을 쓴다
    a = client.get("/v1/alerts").json()["alerts"]
    assert a and a[0]["kind"] == "anomaly"  # 가장 중요한 것이 먼저
    assert client.get("/v1/alerts").json()["alerts"] == []  # 한 번 알린 건 다시 안 알림
    b = client.get("/v1/briefing", params={"slot": "lunch"}).json()
    assert any(i["kind"] == "disclosure" and "NAVER" in i["speech"] for i in b["items"])


def test_alerts_daily_cap():
    client.put("/v1/users/demo/settings", json={"mode": "normal", "alerts_daily_max": 1})
    a = client.get("/v1/alerts").json()["alerts"]
    assert len(a) == 1 and a[0]["kind"] == "anomaly"  # 가장 중요한 것 하나만
    assert client.get("/v1/alerts").json()["alerts"] == []  # 예산을 다 써서 더는 안 옴
    from app import storage
    assert storage.claim_push("demo", "other:000660:x:up", 1) is False  # 다른 알림도 같은 상한
    assert storage.claim_push("demo", a[0]["key"], 1) is True  # 이미 보낸 건 다시 보여줄 수 있음


def test_auth_when_token_set(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "api_token", "secret")
    assert client.get("/v1/portfolio").status_code == 401
    assert client.get("/v1/portfolio", headers={"Authorization": "Bearer secret"}).status_code == 200


def test_mascot_served():
    # 화면(web/)은 이 저장소에서 빼서 air-voice-integration 이 들고 있다. 마스코트만 서빙한다
    assert client.get("/mascot/rig.json").json()["poses"]["thumbs"]["eyes"]
