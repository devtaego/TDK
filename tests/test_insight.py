"""우승작 기준 보강: '왜 움직였나' 설명과 과거 비슷한 공시 뒤 주가 반응."""
import asyncio
import os
from datetime import datetime

os.environ.setdefault("DB_PATH", "test_air.db")

from app import briefing, chat, clock  # noqa: E402
from app.analysis import cause, precedent  # noqa: E402
from app.schemas import IndexQuote, NewsItem  # noqa: E402
from tests.fixtures import install  # noqa: E402

SERIES = [("20260101", 100.0), ("20260102", 100.0), ("20260105", 103.0), ("20260106", 104.0), ("20260107", 110.0),
          ("20260108", 100.0), ("20260109", 95.0), ("20260112", 96.0), ("20260113", 90.0), ("20260114", 91.0)]


def test_category():
    assert precedent.category("단일판매ㆍ공급계약체결") == "공급계약"
    assert precedent.category("주요사항보고서(유상증자결정)") == "유상증자"
    assert precedent.category("기업설명회(IR)개최") is None


def test_reactions_use_next_trading_day_when_time_unknown():
    """반영일 규칙은 데이터팀 반응 분석과 같다: 시각을 모르면 접수일 다음 거래일 (sector_disclosure.effective_trading_day)."""
    past = [("20260105", "단일판매ㆍ공급계약체결"),  # 반영 01-06: 전날 103 → 3거래일째(01-08) 100 = -2.9%
            ("20260109", "단일판매ㆍ공급계약체결"),  # 반영 01-12: 전날 95 → 01-14 91 = -4.2%
            ("20260103", "단일판매ㆍ공급계약체결"),  # 주말 공시 → 01-05 반영: 전날 100 → 01-07 110 = +10%
            ("20260106", "기업설명회(IR)개최"),       # 다른 유형은 제외
            ("20260113", "단일판매ㆍ공급계약체결")]   # 3거래일이 안 지나서 제외
    rets = precedent.reactions(past, SERIES, "공급계약")
    assert [round(r, 1) for r in rets] == [-2.9, -4.2, 10.0]
    p = precedent.summarize("공급계약", rets)
    assert p.n == 3 and p.ups == 1 and round(p.avg, 2) == 0.96


def test_reactions_with_posting_time_follow_1530_rule():
    """DART 웹 게시 시각이 있으면: 15:30 전 게시 → 그날, 15:30 이후 → 다음 거래일."""
    before = precedent.reactions([("20260105", "단일판매ㆍ공급계약체결", "202601051010")], SERIES, "공급계약")
    after = precedent.reactions([("20260105", "단일판매ㆍ공급계약체결", "202601051745")], SERIES, "공급계약")
    assert round(before[0], 1) == 10.0  # 01-05 반영: 01-02 100 → 01-07 110
    assert round(after[0], 1) == -2.9   # 01-06 반영


def test_reactions_exclude_today_and_need_two_cases():
    past = [("20260105", "단일판매ㆍ공급계약체결"), ("20260109", "단일판매ㆍ공급계약체결")]
    rets = precedent.reactions(past, SERIES, "공급계약", exclude_date="20260109")
    assert len(rets) == 1 and precedent.summarize("공급계약", rets) is None


def test_precedent_speech_never_predicts():
    p = precedent.Precedent("공급계약", 3, 2.1, 2, 4.0, -1.0)
    assert "참고용 과거 기록" in precedent.speech(p, "normal")
    assert "앞으로도 그렇다는 뜻은 아니에요" in precedent.speech(p, "easy")
    for m in ("easy", "normal", "investor"):
        assert "오를 거" not in precedent.speech(p, m) and "사세요" not in precedent.speech(p, m)


# 2026-12-08(화) 14:00 KST 기준. 직전 거래일은 12-07(월)
TUE_2PM = datetime(2026, 12, 8, 14, 0, tzinfo=clock.KST)


def _n(title, src="news", posted=""):
    return NewsItem(code="000660", title=title, source=src, published=posted[:8], posted_at=posted)


def _idx(rate, name="코스피"):
    return IndexQuote(name=name, value=2500.0, change_rate=rate)


def _why(rate, z, discs, news=(), index=None, now=TUE_2PM, day=None, removed=False):
    return cause.explain(rate, z, list(discs), list(news), index, move_day=day, now=now, market_removed=removed)


def test_cause_priority():
    disc = _n("단일판매ㆍ공급계약체결", "disclosure", "202612081012")
    assert _why(6.0, 3.0, [disc], [_n("강세")]).kind == "disclosure"
    assert _why(6.0, 3.0, [_n("기업설명회(IR)개최", "disclosure", "202612081012")], [_n("HBM 수주")]).kind == "news"
    assert _why(2.0, 1.2, [], [], _idx(1.5)).kind == "market"
    assert _why(0.5, 0.4, [], [], _idx(-1.0)).kind == "normal"
    assert _why(5.0, 3.0, [], [], _idx(0.3)).kind == "unknown"


def test_cause_market_uses_the_stocks_own_index():
    c = _why(-3.0, 2.5, [], [], _idx(-2.1, "코스닥"))
    assert c.kind == "market" and c.text.startswith("코스닥도 -2.1% 움직여서")
    assert _why(6.0, 3.0, [], [], _idx(1.2)).kind == "unknown"    # 지수 몫이 절반 미만
    assert _why(1.5, 2.0, [], [], _idx(0.8)).kind == "unknown"    # 지수가 1% 미만이면 시장 흐름이라 부르지 않는다
    assert _why(-2.5, 2.0, [], [], _idx(1.5)).kind == "unknown"   # 반대 방향
    assert _why(2.0, 2.0, [], [], None).kind == "unknown"         # 지수를 모르면 단정하지 않는다
    assert _why(2.0, 2.0, [], [], _idx(1.5), removed=True).kind == "unknown"  # 팀 판정은 이미 시장 영향을 뺐다


def test_cause_text_is_hedged():
    c = _why(6.0, 3.0, [_n("단일판매ㆍ공급계약체결", "disclosure", "202612081012")])
    assert c.text.endswith("보여요") and c.text.startswith("오늘 오전 10시 12분 나온")


def test_cause_uses_only_disclosures_before_the_move():
    late = _n("단일판매ㆍ공급계약체결", "disclosure", "202612081621")  # 오늘 장 마감 뒤
    assert _why(6.0, 3.0, [late], now=datetime(2026, 12, 8, 18, 0, tzinfo=clock.KST)).kind == "unknown"
    future = _n("단일판매ㆍ공급계약체결", "disclosure", "202612081350")  # 지금(13:00)보다 뒤 — 있을 수 없지만 막는다
    assert _why(6.0, 3.0, [future], now=datetime(2026, 12, 8, 13, 0, tzinfo=clock.KST)).kind == "unknown"
    old = _n("단일판매ㆍ공급계약체결", "disclosure", "202612071420")  # 어제 장중 — 어제 움직임에 이미 반영
    assert _why(6.0, 3.0, [old]).kind == "unknown"


def test_cause_after_close_disclosure_explains_next_day():
    prev = _n("단일판매ㆍ공급계약체결", "disclosure", "202612071821")  # 어제 장 마감 뒤
    c = _why(6.0, 3.0, [prev])
    assert c.kind == "disclosure" and c.text.startswith("어제 장 마감 뒤(18시 21분) 나온")


def test_cause_morning_talks_about_previous_session():
    # 09:00 전에는 키움 등락률이 직전 거래일(12-07) 것이다. 오늘 07:30 공시는 그 움직임의 원인이 아니다
    early = datetime(2026, 12, 8, 8, 0, tzinfo=clock.KST)
    today_am = _n("단일판매ㆍ공급계약체결", "disclosure", "202612080730")
    assert _why(6.0, 3.0, [today_am], now=early).kind == "unknown"
    fri_eve = _n("단일판매ㆍ공급계약체결", "disclosure", "202612041900")  # 금요일 장 마감 뒤 → 월요일 움직임
    c = _why(6.0, 3.0, [fri_eve], now=early)
    assert c.kind == "disclosure" and c.text.startswith("지난 금요일 장 마감 뒤(19시) 나온")


def test_cause_without_posted_time_is_not_causal():
    untimed = _n("단일판매ㆍ공급계약체결", "disclosure")
    untimed = untimed.model_copy(update={"published": "20261208"})
    c = _why(6.0, 3.0, [untimed])
    assert c.kind == "disclosure_untimed" and "보여요" not in c.text and "알 수 없어요" in c.text


def test_chat_why_includes_precedent(monkeypatch):
    install(monkeypatch)
    reply, tools = asyncio.run(chat.rule_based("하이닉스 왜 올랐어", "normal"))
    assert tools == ["get_move_reason"]
    assert "공급계약체결 공시 영향으로 보여요" in reply and "3번 있었는데" in reply


def test_chat_past_question_goes_to_precedent(monkeypatch):
    install(monkeypatch)
    reply, _ = asyncio.run(chat.rule_based("하이닉스 예전에도 이런 공시 있었어?", "easy"))
    assert "비슷한 공시를 3번" in reply


def test_briefing_merges_cause_disclosure_into_anomaly(monkeypatch):
    install(monkeypatch)
    b = asyncio.run(briefing.build_briefing("insight-test", "close", mark=False))
    anomaly_items = [i for i in b.items if i.kind == "anomaly"]
    assert anomaly_items and anomaly_items[0].data["cause"] == "disclosure"
    assert "3거래일" in anomaly_items[0].speech
    # 같은 공시를 별도 항목으로 또 읽지 않는다
    assert not [i for i in b.items if i.kind == "disclosure" and i.data["code"] == "000660"]
