import asyncio

import pytest

from app import chat
from app.schemas import Holding
from app.services import market as mk
from app.stt_fix import fix_transcript

HS = [
    Holding(code="000660", name="SK하이닉스", qty=130, avg_price=1322681, price=1233000, change_rate=-1.0),
    Holding(code="005930", name="삼성전자", qty=1, avg_price=219500, price=184200, change_rate=-0.3),
    Holding(code="033780", name="KT&G", qty=1000, avg_price=120000, price=130000, change_rate=0.5),
]


@pytest.fixture
def held(monkeypatch):
    async def h(stale_ok=0):
        return HS
    monkeypatch.setattr(chat.market, "holdings", h)


@pytest.mark.parametrize("q,want", [
    ("수익률 제일 나쁜 종목은", "수익률이 가장 낮은 종목은 삼성전자"),
    ("어떤 종목이 제일 손해야", "수익률이 가장 낮은 종목은 삼성전자"),
    ("수익 제일 많이 난 종목", "가장 수익이 큰 종목은 KT&G"),
    ("비중 알려줘", "비중은 SK하이닉스"),
    ("제일 많이 가진 종목", "비중은 SK하이닉스"),
    ("종목별 수익률 알려줘", "종목별로"),
])
def test_portfolio_detail(held, q, want):
    msg, tools = asyncio.run(chat.rule_based(fix_transcript(q), "normal"))
    assert want in msg and tools == ["get_portfolio"]


def test_common_words_not_listed_name(monkeypatch):
    monkeypatch.setattr(mk, "_listed", {"제일연마": "001560", "제일약품": "271980", "알테오젠": "196170"})
    assert fix_transcript("수익률 제일 나쁜 종목은") == "수익률 제일 나쁜 종목은"
    assert fix_transcript("제일 약품 얼마야") == "제일약품 얼마야"
    assert fix_transcript("알테 오젠 왜 올랐어") == "알테오젠 왜 올랐어"


def test_stt_off_and_bad_input(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.config import settings
    c = TestClient(app)
    monkeypatch.setattr(settings, "whisper_url", "")
    assert c.post("/v1/stt", content=b"RIFF0000").status_code == 503
    monkeypatch.setattr(settings, "whisper_url", "http://127.0.0.1:1/inference")
    assert c.post("/v1/stt", content=b"nope").status_code == 400
    assert c.post("/v1/stt", content=b"RIFF0000WAVE").status_code == 503
    assert c.get("/health").json()["sources"]["stt"] == "whisper"


def test_stt_ok(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app, stt_whisper
    from app.config import settings
    monkeypatch.setattr(settings, "whisper_url", "http://x/inference")
    async def fake(wav, prompt=""):
        assert "키바야" in prompt
        return "키바야 멈춰"
    monkeypatch.setattr(stt_whisper, "transcribe", fake)
    assert TestClient(app).post("/v1/stt", content=b"RIFF0000WAVE").json() == {"text": "키바야 멈춰"}


def test_drop_prompt_echo():
    from app.stt_whisper import drop_prompt_echo
    assert drop_prompt_echo("KT&G SKR", "KT&G SK하이닉스") == ""
    assert drop_prompt_echo("SK하이닉스", "KT&G SK하이닉스") == ""
    assert drop_prompt_echo("키바야", "KT&G") == "키바야"
    assert drop_prompt_echo("SK하이닉스 왜 떨어졌어", "SK하이닉스") == "SK하이닉스 왜 떨어졌어"


def test_settings_ui_roundtrip(tmp_path, monkeypatch):
    from app import storage
    from app.schemas import UserSettings
    monkeypatch.setattr(storage.settings, "db_path", str(tmp_path / "s.db"))
    s = UserSettings(ui={"kiba-easy": "1", "kiba-wh": "0"})
    storage.save_settings("ui-test", s)
    assert storage.get_settings("ui-test").ui == {"kiba-easy": "1", "kiba-wh": "0"}
    assert UserSettings().ui == {}
