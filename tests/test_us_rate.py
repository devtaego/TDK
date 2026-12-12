"""미국 연준 금리 결과 (12/10): 대화·아침 브리핑."""
import asyncio
from datetime import date

from app.chat import rule_based
from app.clients import calendar


def test_last_fomc_and_speech():
    assert calendar.last_fomc(date(2026, 12, 10))[0] == date(2026, 12, 9)
    assert calendar.last_fomc(date(2026, 12, 8))[0] == date(2026, 10, 28)
    sp = calendar.us_rate_speech("normal", date(2026, 12, 10))
    assert "4%에서 4.25% 사이" in sp and "0.25%포인트 인상" in sp
    assert "조금 올렸어요" in calendar.us_rate_speech("easy", date(2026, 12, 10))
    assert calendar.us_rate_brief(date(2026, 12, 11))
    assert calendar.us_rate_brief(date(2026, 12, 14)) == ""


def _ask(q):
    r = asyncio.run(rule_based(q, "normal"))
    return r[0] if isinstance(r, tuple) else r


def test_chat_us_rate_questions():
    for q in ["미국 금리 얼마야", "FOMC 결과 어떻게 됐어", "연준 금리 올렸어?"]:
        a = _ask(q)
        assert a and "4.25%" in a, (q, a)
    a = _ask("연준 금리 결정 언제야")
    assert not a or "4.25%" not in a
