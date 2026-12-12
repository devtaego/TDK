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
