"""실서버에서 고객 정보가 든 문장이 ElevenLabs로 나가지 않는지 실제 요청 본문으로 확인한다."""
import ast
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import tts
from app.clients import elevenlabs
from app.config import settings
from app.main import app
from app.services.market import market

from . import fixtures

client = TestClient(app)
APP = Path(tts.__file__).parent
PUBLIC_KINDS = {"overseas", "macro", "schedule"}


@pytest.fixture
def sent(monkeypatch):
    """ElevenLabs로 나간 문장을 기록한다. 서버 안 합성은 b'local'로 대신한다."""
    fixtures.install(monkeypatch)
    state = {"texts": [], "status": 200}

    async def macro():
        return [("기준금리", 3.25)]

    def post(url, **kw):
        state["texts"].append(kw["json"]["text"])
        state["body"] = json.dumps([url, kw["params"], kw["json"]], ensure_ascii=False)
        return httpx.Response(state["status"], content=b"eleven", request=httpx.Request("POST", url))

    monkeypatch.setattr(market, "macro", macro)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "fake-key")
    monkeypatch.setattr(settings, "kiwoom_use_mock_server", False)
    monkeypatch.setattr(elevenlabs.httpx, "post", post)
    monkeypatch.setattr(tts, "synthesize", lambda *_: b"local")
    elevenlabs.synthesize.cache_clear()
    yield state
    elevenlabs.synthesize.cache_clear()


def say(text):
    return client.post("/v1/tts", json={"text": text}).content


@pytest.mark.parametrize("mode", ["easy", "normal", "investor"])
def test_only_public_briefing_items_leave(sent, mode):
    client.put("/v1/users/demo/settings", json={"mode": mode})
    kinds = set()
    for slot in ("morning", "lunch", "close", "night", "weekend"):
        r = client.get("/v1/briefing", params={"slot": slot, "mark": False}).json()
        assert say(r["script"]) == b"local"  # 자산 이야기가 섞인 전체 대본
        for i in r["items"]:
            kinds.add(i["kind"])
            assert say(i["speech"]) == (b"eleven" if i["kind"] in PUBLIC_KINDS else b"local"), i["kind"]
    for a in client.get("/v1/alerts", params={"mark": False}).json()["alerts"]:
        assert say(a["speech"]) == b"local"
    assert kinds >= PUBLIC_KINDS | {"summary", "anomaly", "impact", "disclosure", "news", "watch", "weekly"}


@pytest.mark.parametrize("question, where", [
    ("미국 증시 어때", b"eleven"), ("코스피 어때", b"eleven"), ("기준금리 얼마야", b"eleven"), ("이번 주 일정 뭐 있어", b"eleven"), ("고마워", b"eleven"),
    ("내 수익률 알려줘", b"local"), ("삼성전자 얼마야", b"local"), ("내 종목 뉴스 있어?", b"local"),
    ("삼성전자 뉴스", b"local"), ("네이버 공시 있어?", b"local"), ("보유 종목 뭐 있어", b"local"), ("브리핑 해줘", b"local"),
])
def test_chat_replies(sent, question, where):
    assert say(client.post("/v1/chat", json={"message": question}).json()["reply"]) == where


def test_anything_added_by_the_app_stays_inside(sent):
    reply = client.post("/v1/chat", json={"message": "미국 증시 어때"}).json()["reply"]
    assert say(reply + " 홍길동 고객님") == say("처음 보는 문장") == b"local"
    assert sent["texts"] == []


def test_request_has_no_user_and_is_not_repeated(sent):
    reply = client.post("/v1/chat", json={"message": "미국 증시 어때"}).json()["reply"]
    assert say(reply) == say(reply) == b"eleven" and sent["texts"] == [reply]
    assert "demo" not in sent["body"]


def test_mock_server_reads_everything_with_elevenlabs(sent, monkeypatch):
    monkeypatch.setattr(settings, "kiwoom_use_mock_server", True)
    reply = client.post("/v1/chat", json={"message": "내 수익률 알려줘"}).json()["reply"]
    assert say(reply) == b"eleven" and sent["texts"] == [reply]


def test_failure_uses_local_voice(sent, caplog):
    sent["status"] = 401
    assert say(client.post("/v1/chat", json={"message": "고마워"}).json()["reply"]) == b"local"
    assert "fake-key" not in caplog.text


def test_elevenlabs_is_called_only_from_tts():
    tree = ast.parse((APP / "clients/elevenlabs.py").read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported == {"functools", "httpx"}
    files = {p.name: p.read_text(encoding="utf-8") for p in APP.rglob("*.py")}
    assert [n for n, t in files.items() if "api.elevenlabs.io" in t] == ["elevenlabs.py"]
    assert [n for n, t in files.items() if "import elevenlabs" in t or "elevenlabs.synthesize" in t] == ["tts.py"]
