from datetime import datetime
from zoneinfo import ZoneInfo

from app.briefing import impact_speech, summary_speech

KST = ZoneInfo("Asia/Seoul")


def test_summary_rotates_and_names_driver():
    outs = {summary_speech("normal", 52_300_000, 412_000, 8.3, "close", datetime(2026, 12, d, 15, 40, tzinfo=KST), ("삼성전자", 300_000))
            for d in (9, 10, 11)}
    assert len(outs) == 3
    assert all("삼성전자가 가장 많이 보탰어요" in o for o in outs)


def test_summary_flat_day():
    s = summary_speech("normal", 52_300_000, 12_000, -3.1, "lunch", datetime(2026, 12, 9, 12, tzinfo=KST))
    assert "거의 그대로" in s and "마이너스 3.1%" in s


def test_impact_gets_shorter_by_rank():
    a, b, c = (impact_speech("normal", "SK하이닉스", 2.1, 180_000, 0.3, r) for r in range(3))
    assert "비중" in a and "비중" not in b and "비중" not in c
    assert len(a) > len(b) > len(c)
