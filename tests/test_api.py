from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.briefing import KST, trading_day
from app.config import settings
from app.main import app
from app.speech import krw, krw_approx, move

from .fixtures import install

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    install(monkeypatch)  # 외부 API 대신 고정 데이터 사용 (앱 코드에는 목업이 없다)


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
    assert r["script"].startswith("좋은 아침" if slot == "morning" else "키바")
    scores = [i["score"] for i in r["items"]]
    assert scores == sorted(scores, reverse=True)


def test_overseas_item_has_every_index():
    r = client.get("/v1/briefing", params={"slot": "morning", "mark": False}).json()  # 해외 항목은 아침·밤 슬롯에만 나온다
    overseas = [i for i in r["items"] if i["kind"] == "overseas"]
    assert overseas and len(overseas[0]["data"]["indices"]) == 3  # 나스닥100·S&P500·다우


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
    assert a[0]["kind"] == "anomaly"
    # 같은 종목(SK하이닉스)의 중요 공시는 이상 변동 알림 하나로 합친다 (하루 알림 칸 아끼기)
    assert "공급계약" in a[0]["speech"] and a[0]["data"]["merged_keys"]
    assert not any(x["kind"] == "disclosure" and x["data"]["code"] == "000660" for x in a)
    assert client.get("/v1/alerts").json()["alerts"] == []  # 한 번 알린 건 다시 안 알림
    client.post("/v1/users/demo/reset-delivered")
    assert client.get("/v1/alerts").json()["alerts"]


def test_alerts_daily_cap():
    from app import storage
    client.post("/v1/users/demo/reset-delivered")
    client.put("/v1/users/demo/settings", json={"mode": "normal", "alerts_daily_max": 1})
    try:
        a = client.get("/v1/alerts").json()["alerts"]
        assert len(a) == 1 and a[0]["kind"] == "anomaly"  # 가장 중요한 것 하나만
        assert storage.claim_push("demo", "other:000660:x", 1) is False  # 다른 알림도 같은 상한
        assert storage.claim_push("demo", a[0]["key"], 1) is True  # 이미 보낸 건 다시 보여줄 수 있음
    finally:
        client.put("/v1/users/demo/settings", json={"mode": "normal"})
        client.post("/v1/users/demo/reset-delivered")


@pytest.mark.parametrize("msg,expect", [
    ("삼성전자 지금 얼마야", "7만 1천300 원"),
    ("하이닉스 왜 올랐어", "SK하이닉스는 오늘 6.8% 올랐어요"),
    ("네이버 공시 있어?", "타법인주식"),
    ("내 수익률 어때", "총 평가금액"),
    ("내 종목 어때?", "총 평가금액"),  # 앱 홈의 제안 문구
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
    monkeypatch.setattr(settings, "api_token", "secret")
    assert client.get("/v1/portfolio").status_code == 401
    assert client.get("/v1/portfolio", headers={"Authorization": "Bearer 토큰".encode()}).status_code == 401
    assert client.get("/v1/portfolio", headers={"Authorization": "Bearer secret"}).status_code == 200


def test_mascot_served():
    assert client.get("/mascot/rig.json").json()["poses"]["thumbs"]["eyes"]


@pytest.mark.parametrize("code, now, day", [
    ("005930", (2026, 12, 11, 10), "2026-12-11"),  # 금요일 장중
    ("005930", (2026, 12, 13, 15), "2026-12-11"),  # 일요일에도 금요일 등락률이 보인다
    ("005930", (2026, 12, 14, 8), "2026-12-11"),  # 월요일 개장 전
    ("005930", (2026, 12, 14, 9), "2026-12-14"),
    ("NVDA", (2026, 12, 11, 23), "2026-12-10"),  # 겨울 23:00 = 뉴욕 9:00, 아직 개장 전 (목요일 장)
    ("NVDA", (2026, 12, 11, 23, 30), "2026-12-11"),  # 겨울 23:30 = 뉴욕 9:30 개장 (금요일 장)
    ("NVDA", (2026, 7, 10, 22, 30), "2026-07-10"),  # 여름(서머타임) 22:30 개장
    ("NVDA", (2026, 12, 12, 5), "2026-12-11"),  # 한국 날짜가 바뀌어도 같은 장
])
def test_trading_day(code, now, day):
    assert trading_day(code, datetime(*now, tzinfo=KST)) == day
