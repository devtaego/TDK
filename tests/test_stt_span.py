"""띄어 적힌 종목 이름 보정 (한미 서연 스 → 한미사이언스) 과 줄임말."""
import pytest

from app.services import market as m
from app.services.market import market
from app.stt_fix import fix_transcript


@pytest.fixture(autouse=True)
def listed(monkeypatch):
    monkeypatch.setattr(m, "_listed", {"서연": "007860", "한미사이언스": "008930", "대한항공": "003490"})


@pytest.mark.parametrize("raw,want", [
    ("한미 서연 스 얼마야", "한미사이언스 얼마야"),
    ("한미 서연스 왜 올랐어", "한미사이언스 왜 올랐어"),
    ("한미 싸이언스 얼마야", "한미사이언스 얼마야"),
    ("대한 항공 어때", "대한항공 어때"),
    ("하이닉쓰 왜 올랐어", "하이닉스 왜 올랐어"),
    ("오늘 시장 어때", "오늘 시장 어때"),
    ("내 수익률 알려 줘", "내 수익률 알려 줘"),
])
def test_span_fix(raw, want):
    assert fix_transcript(raw) == want


def test_resolve_short_names():
    assert market.resolve_code(fix_transcript("한미 서연 스 얼마야")) == "008930"
    assert market.resolve_code("하닉 얼마야") == "000660"
    assert market.resolve_code("삼바 어때") == "207940"


@pytest.mark.parametrize("t,want", [("없음", True), ("아니요 없어요", True), ("괜찮아", True), ("끝", True), ("종료", True),
                                    ("아니 삼성전자 말고 하이닉스", False), ("삼성전자 얼마야", False)])
def test_end_words(t, want):
    from app.chat import _wants_end
    assert _wants_end(t) is want
