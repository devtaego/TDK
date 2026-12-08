"""수급(투자자별 순매수) 문장: 사실만, 단위는 백만원."""
import asyncio

from app import chat
from app.analysis.flow import flow_speech, streak
from app.clients.kiwoom import KiwoomClient
from tests.fixtures import install

ROWS = [  # 최신 → 과거, 백만원
    {"dt": "20261207", "ind": -15000, "frgn": 12000, "orgn": -4000},
    {"dt": "20261204", "ind": -3000, "frgn": 800, "orgn": 500},
    {"dt": "20261203", "ind": 100, "frgn": 300, "orgn": -200},
    {"dt": "20261202", "ind": 100, "frgn": -300, "orgn": -200},
]


def test_streak_and_speech():
    assert streak(ROWS, "frgn") == 3 and streak(ROWS, "orgn") == -1
    assert flow_speech(ROWS) == "오늘 지금까지 외국인은 약 120억 원 순매수, 기관은 약 40억 원 순매도예요. 외국인은 3거래일 연속 순매수예요."
    assert flow_speech([]) == ""


def test_parse_ka10059(monkeypatch):
    k = KiwoomClient("a", "b")

    async def fake_post(path, api_id, body):
        assert api_id == "ka10059" and body["amt_qty_tp"] == "1" and body["trde_tp"] == "0"
        return {"stk_invsr_orgn": [{"dt": "20261204", "ind_invsr": "-3000", "frgnr_invsr": "+800", "orgn": "+500"},
                                   {"dt": "20261207", "ind_invsr": "-15000", "frgnr_invsr": "+12000", "orgn": "-4000"}]}
    monkeypatch.setattr(k, "_post", fake_post)
    rows = asyncio.run(k.investor_flow("005930"))
    assert rows[0] == {"dt": "20261207", "ind": -15000.0, "frgn": 12000.0, "orgn": -4000.0}


def test_chat_flow_question(monkeypatch):
    install(monkeypatch)
    async def flows(code):
        return ROWS
    monkeypatch.setattr(chat.market, "investor_flow", flows)
    reply, used = asyncio.run(chat.rule_based("삼성전자 외국인 수급 어때", "normal"))
    assert used == ["get_investor_flow"] and "외국인은 3거래일 연속 순매수" in reply


def test_flow_threshold_follows_stock_size():
    """수급 금액은 그 종목 하루 평균 거래대금의 3% 이상일 때만 말한다 (12-08)."""
    big = 1_500_000_000_000   # 하루 1.5조 원 (대형주): 기준 450억
    small = 2_000_000_000     # 하루 20억 원: 기준 6천만 원
    assert "외국인은 약 120억 원" not in flow_speech(ROWS, avg_value_won=big)
    assert flow_speech(ROWS, avg_value_won=big) == "외국인은 3거래일 연속 순매수예요."  # 연속 일수는 금액과 상관없이
    tiny = [{"dt": "20261207", "frgn": 80, "orgn": -10}]  # 8천만 원 / 1천만 원 (백만원 단위)
    assert flow_speech(tiny, avg_value_won=small) == "오늘 지금까지 외국인은 약 8,000만 원 순매수예요."
    assert flow_speech(tiny) == ""  # 거래대금을 모르면 예전 1억 원 기준


def test_avg_trade_value_from_ka10081(monkeypatch):
    from app.services.market import MarketService
    m = MarketService()
    k = KiwoomClient("a", "b")

    async def amounts(code):
        from datetime import date
        return [(f"202611{d:02d}", 3000.0) for d in range(1, 31)] + [(date.today().strftime("%Y%m%d"), 999999.0)]  # 오늘은 뺀다
    monkeypatch.setattr(k, "daily_amounts", amounts)
    m.kiwoom = k
    assert asyncio.run(m.avg_trade_value("005930")) == 3_000_000_000  # 30억 원
    assert asyncio.run(m.avg_trade_value("NVDA")) is None


def test_parse_ka10081_amounts(monkeypatch):
    k = KiwoomClient("a", "b")

    async def fake_post(path, api_id, body):
        assert api_id == "ka10081"
        return {"stk_dt_pole_chart_qry": [{"dt": "20261204", "cur_prc": "190900", "trde_prica": "5195324"},
                                          {"dt": "20261203", "cur_prc": "192000", "trde_prica": "3315064"}]}
    monkeypatch.setattr(k, "_post", fake_post)
    assert asyncio.run(k.daily_amounts("005930")) == [("20261203", 3315064.0), ("20261204", 5195324.0)]
