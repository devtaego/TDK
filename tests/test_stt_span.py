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


def test_resolve_correction_and_held_prefix(monkeypatch):
    from app.services import market as m
    monkeypatch.setattr(m, "_held_names", {"삼성전자": "005930", "SK하이닉스": "000660"})
    svc = m.market
    assert svc.resolve_code("아니 삼성전자 말고 하이닉스") == "000660"  # 고쳐 말한 쪽
    assert svc.resolve_code("삼성 얼마야") == "005930"  # 보유 중 '삼성'으로 시작하는 게 하나
    monkeypatch.setattr(m, "_held_names", {"삼성전자": "005930", "삼성바이오로직스": "207940"})
    assert svc.resolve_code("삼성 얼마야") is None  # 둘이면 고르지 않는다


@pytest.mark.parametrize("raw,want", [
    ("키바야 삼성전자 얼마야", "삼성전자 얼마야"),
    ("올랐어요키바야 삼성전자 얼마야", "삼성전자 얼마야"),
    ("키바야 키바야 하이닉스 왜 올랐어", "하이닉스 왜 올랐어"),
    ("Kiba야 테슬라", "테슬라"),
    ("키바가 뭐야", "키바가 뭐야"),
    ("기바아, 내 수익률", "내 수익률"),
])
def test_strip_wake(raw, want):
    from app.stt_fix import strip_wake
    assert strip_wake(raw) == want


def test_fix_from_full_listed(monkeypatch):
    from app.services import market as m
    from app import stt_fix
    monkeypatch.setattr(m, "_listed", {"에코프로비엠": "247540", "두산에너빌리티": "034020", "올릭스": "226950", "뉴파워프라즈마": "144960"})
    stt_fix._SPAN_IDX["n"] = -1
    assert stt_fix.fix_transcript("에코프러비엠 왜 올랐어") == "에코프로비엠 왜 올랐어"
    assert stt_fix.fix_transcript("두산에너빌러티 얼마야") == "두산에너빌리티 얼마야"
    assert stt_fix.fix_transcript("올랐어 뉴스 있어") == "올랐어 뉴스 있어"  # 일반 낱말은 그대로
    stt_fix._SPAN_IDX["n"] = -1
