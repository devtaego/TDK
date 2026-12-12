import asyncio

from app import news_sum
from app.briefing import overseas_speech
from types import SimpleNamespace as N
from datetime import datetime
from zoneinfo import ZoneInfo


def test_ok_filters_unsafe_and_long():
    assert news_sum._ok("HBM 공급 계약을 새로 맺었어요") == "HBM 공급 계약을 새로 맺었어요."
    assert news_sum._ok("주가가 오를 것으로 보여요.") is None
    assert news_sum._ok("가" * 100 + "요.") is None
    assert news_sum._ok("계약 체결") is None  # 말끝이 문장이 아니면 제목 문장으로


def test_no_key_falls_back(monkeypatch):
    monkeypatch.setattr(news_sum.settings, "anthropic_api_key", "")
    assert asyncio.run(news_sum.one_line("삼성전자", "제목", "본문")) is None


def test_overseas_flow_first():
    t = datetime(2026, 12, 10, 8, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    ix = [N(name="나스닥100", change_rate=1.2), N(name="S&P500", change_rate=0.8), N(name="다우", change_rate=0.3)]
    sp = overseas_speech("normal", ix, "morning", t, codes=["000660"])
    assert sp.startswith("밤사이 미국 증시는 세 지수가 모두 올랐어요.")
    assert "나스닥이 상대적으로 강했어요" in sp and "SK하이닉스" in sp


def test_check_flow_drops_conflicting_held(monkeypatch):
    from app import briefing

    async def flow(code):
        return [{"dt": "20261210", "frgn": 107400.0, "orgn": 6400.0, "ind": -1.0}]
    monkeypatch.setattr(briefing.market, "investor_flow", flow)
    g = {"flow": {"frgn_buy": "삼성바이오로직스", "frgn_sell": "SK하이닉스"}}
    out = asyncio.run(briefing._check_flow(g, {"000660": "SK하이닉스"}))
    assert out["flow"] == {"frgn_buy": "삼성바이오로직스"}
