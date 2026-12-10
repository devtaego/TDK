"""음성 프로토타입 통합: 받아쓰기 보정, 보유 수량 질문, 서버 음성 합성."""
import asyncio

import pytest

from app import chat, tts
from app.config import settings
from app.schemas import ChatRequest
from app.stt_fix import fix_transcript
from tests.fixtures import install


@pytest.mark.parametrize("heard, fixed", [
    ("삼천 몇주 있었지", "삼전 몇주 있었지"),
    ("하이닉쓰 왜 올랐어", "하이닉스 왜 올랐어"),
    ("하이 닉스 얼마야", "하이닉스 얼마야"),
    ("엔비디야 얼마야", "엔비디아 얼마야"),
    ("내이버 몇 주", "네이버 몇 주"),
    ("수익율 어때", "수익률 어때"),
    ("헤이 키바 삼성 전자 얼마야", "삼성전자 얼마야"),
    ("키바야 삼성 전자 얼마야", "삼성전자 얼마야"),
    ("기바야, 오늘 수익률 어때", "오늘 수익률 어때"),
])
def test_fix_transcript(heard, fixed):
    assert fix_transcript(heard) == fixed


@pytest.mark.parametrize("text", ["현재가 얼마야", "삼천원", "현재 시장 분위기", "그만", "응 이어서", "다음 주 일정은"])
def test_fix_keeps_real_words(text):
    assert fix_transcript(text) == text


def _ask(msg, monkeypatch, mode="normal"):
    install(monkeypatch)
    monkeypatch.setattr(chat.storage, "get_settings", lambda uid: chat.storage.UserSettings(mode=mode))
    return asyncio.run(chat.handle_chat(ChatRequest(message=msg)))


def test_qty_question(monkeypatch):
    r = _ask("삼전 몇주 있었지?", monkeypatch)
    assert r.reply.startswith("삼성전자는 50주 갖고 계세요")
    assert r.tools_used == ["get_portfolio"]


def test_qty_with_misheard_name(monkeypatch):
    r = _ask("하이닉쓰 몇 주 있어", monkeypatch)
    assert "SK하이닉스는 10주" in r.reply
    assert r.heard == "하이닉스 몇 주 있어"


@pytest.mark.parametrize("msg", ["내 가지고 있는 삼천량", "내가 가지고 있는 삼전 양", "삼전 보유량", "내가 갖고 있는 삼성전자"])
def test_qty_casual_phrasing(msg, monkeypatch):
    assert _ask(msg, monkeypatch).reply.startswith("삼성전자는 50주 갖고 계세요")


def test_trading_volume_is_not_qty(monkeypatch):
    assert "갖고 계세요" not in _ask("삼전 거래량 어때", monkeypatch).reply


def test_qty_not_held(monkeypatch):
    assert "갖고 계신 주식이 없어요" in _ask("카카오 몇 주 있어", monkeypatch).reply


def test_holdings_list(monkeypatch):
    r = _ask("나 뭐 갖고 있지", monkeypatch)
    assert r.reply == "지금 갖고 계신 건 삼성전자 50주, SK하이닉스 10주, 키움증권 15주, NAVER 8주예요."


def test_qty_investor_mode_is_short(monkeypatch):
    r = _ask("삼전 몇 주", monkeypatch, mode="investor")
    assert r.reply.startswith("삼성전자 50주, 평균")


def test_profit_question_still_goes_to_quote(monkeypatch):
    assert "수익률" in _ask("삼전 수익 얼마야", monkeypatch).reply


def test_tts_off_returns_503(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(settings, "ncp_clova_id", "")
    monkeypatch.setattr(settings, "tts_engine", "off")  # 맥에서는 auto가 say로 잡혀 200이 됨
    r = TestClient(app).post("/v1/tts", json={"text": "안녕하세요"})
    assert r.status_code == 503


def test_tts_returns_mp3_and_caches(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    calls = []

    class FakeResp:
        content = b"ID3fake"
        def raise_for_status(self): pass

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, data, headers):
            calls.append(data)
            return FakeResp()

    monkeypatch.setattr(settings, "ncp_clova_id", "id")
    monkeypatch.setattr(settings, "ncp_clova_secret", "secret")
    monkeypatch.setattr(tts.httpx, "AsyncClient", FakeClient)
    tts._cache.clear()
    c = TestClient(app)
    for _ in range(2):
        r = c.post("/v1/tts", json={"text": "삼성전자는 50주(보유) 갖고 계세요.", "rate": 1.2})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content == b"ID3fake"
    assert len(calls) == 1  # 같은 문장은 캐시
    assert calls[0]["text"] == "삼성전자는 오십 주, 보유, 갖고 계세요." and calls[0]["speed"] == "-2"


def test_tts_macos_engine(monkeypatch):
    """클로바 키가 없고 맥이면 say로 만든 m4a(audio/mp4)를 보낸다."""
    import sys
    import shutil
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(settings, "ncp_clova_id", "")
    monkeypatch.setattr(settings, "tts_engine", "auto")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n)
    runs = []

    def fake_run(cmd, **kw):
        runs.append(cmd)
        if cmd[0] == "afconvert":
            open(cmd[-1], "wb").write(b"m4a-bytes")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    tts._cache.clear()
    c = TestClient(app)
    assert c.get("/health").json()["sources"]["tts"].startswith("macos:")
    r = c.post("/v1/tts", json={"text": "-삼성전자는 7만 원이에요.", "rate": 1.0})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mp4" and r.content == b"m4a-bytes"
    assert runs[0][:3] == ["say", "-v", settings.macos_voice] and "-f" in runs[0]  # 문장은 파일로 넘김
    monkeypatch.setattr(settings, "tts_engine", "off")
    assert c.post("/v1/tts", json={"text": "안녕"}).status_code == 503


def test_iphone_shortname_mishearing_fixed():
    from app.stt_fix import fix_transcript
    assert fix_transcript("삼 사 얼마야").startswith("삼전")
    assert fix_transcript("한닉 왜 떨어졌어").startswith("하닉")
    assert "삼전" not in fix_transcript("삼사월 일정 알려줘")


def test_spoken_abbreviations_resolve_to_right_stock():
    from app.services.market import market
    assert market.resolve_code("에스케이 바팜 어때") == "326030"
    assert market.resolve_code("SK 바팜 어때") == "326030"
    assert market.resolve_code("케이티앤지 얼마") == "033780"
    assert market.resolve_code("키티앤지 얼마") == "033780"
    assert market.resolve_code("엔비 얼마야") == "NVDA"
    assert market.resolve_code("하닉 얼마야") == "000660"


def test_iphone_hanik_variants():
    from app.stt_fix import fix_transcript
    from app.services.market import market
    for t in ["하이가 얼마니", "하니가 얼마야"]:
        assert market.resolve_code(fix_transcript(t)) == "000660", t


def test_news_titles_read_cleanly():
    from app.plain import plain_news
    from app.speech import headline
    assert plain_news("SK하이닉스, 협력사 금융 지원 확대", "SK하이닉스") == "협력사 금융 지원 확대"
    assert plain_news("SK하이닉스", "SK하이닉스") == ""
    h = headline("[단독] 한미사이언스 11%↓ ③ 액상형 문 다시 두드릴까")
    assert "↓" not in h and "③" not in h and "하락" in h


def test_news_symbols_and_acronyms():
    from app.plain import plain_news
    from app.speech import headline
    h = headline("HBM3E 양산 추격⋯삼성전자•SK하이닉스 긴장")
    assert "⋯" not in h and "•" not in h
    assert plain_news("HBM3E 양산 추격, 반도체 업계 긴장 고조", "SK하이닉스") == "반도체 업계 긴장 고조"
