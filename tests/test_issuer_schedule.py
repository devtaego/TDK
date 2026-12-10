"""내 종목 공시 일정의 브리핑 점수·일정 카드 반응도 (briefing 브랜치에서 인수인계, 2026-12-09)."""
import asyncio

from app import briefing
from app.analysis import disclosure_reaction as dr, importance
from app.schemas import ScheduleEvent
from app.services.market import market

from . import fixtures

TABLE = dr.build_table([{"type": "유상증자", "sector": "", "size": "전체", "relative": 1.6, "ci_low": 1.2, "n": 300}], [])
EQUITY = ScheduleEvent(date="내일", title="키움증권 유상증자 납입일", type_code="CAPITAL.EQUITY_ISSUE", codes=["039490"])
MEETING = ScheduleEvent(date="모레", title="키움증권 정기주주총회", type_code="GOVERNANCE.MEETING_VOTE", codes=["039490"])


def test_score_is_stars_times_one_plus_weight():
    assert importance.issuer_schedule_score(1.0, 0.0) == 30 and importance.issuer_schedule_score(1.0, 0.5) == 45
    assert briefing.issuer_base(EQUITY, "039490", TABLE) == 0.76  # 측정 칸 strong 1.6배
    assert briefing.issuer_base(EQUITY, "039490", dr.Table()) == 1.0  # 표가 없으면 키워드 표 (유상증자 = 상)
    assert briefing.issuer_base(MEETING, "039490", TABLE) == 0.3  # 반응을 재지 않은 공시


def test_reaction_for_card():
    assert briefing.issuer_reaction(EQUITY, TABLE) == {"level": "strong", "times": 1.6, "text": "평소의 1.6배"}
    assert briefing.issuer_reaction(MEETING, TABLE)["text"] == "반응 측정 전"


def test_my_disclosure_schedule_can_come_first(monkeypatch):
    """보유 비중이 있는 종목의 유상증자 일정은 거시 일정(5점)보다 먼저 나온다."""
    fixtures.install(monkeypatch)

    async def schedule(days=7, codes=None):
        return [ScheduleEvent(date="오늘", title="금통위"), MEETING.model_copy(update={"codes": codes[:1]}),
                EQUITY.model_copy(update={"codes": codes[:1]})]

    async def disclosure_table(codes):
        return TABLE

    monkeypatch.setattr(market, "schedule", schedule)
    monkeypatch.setattr(market, "disclosure_table", disclosure_table)
    r = asyncio.run(briefing.build_briefing("demo", "morning", mark=False))
    sched = [i for i in r.items if i.kind == "schedule"]
    assert sched and sched[0].title == "키움증권 유상증자 납입일" and sched[0].score > 5


def test_schedule_card_shows_reaction_instead_of_stars(monkeypatch):
    """화면 '이번 주 일정' 카드: 공시 일정은 imp 없이 react, 거시 일정은 별."""
    from fastapi.testclient import TestClient
    from app.main import app
    fixtures.install(monkeypatch)

    async def schedule(days=7, codes=None):
        return [ScheduleEvent(date="오늘", title="미국 연준 기준금리 결정"), EQUITY, MEETING,
                ScheduleEvent(date="모레", title="생산자물가 발표", stars=1)]

    async def disclosure_table(codes):
        assert codes == ["039490"]
        return TABLE

    monkeypatch.setattr(market, "schedule", schedule)
    monkeypatch.setattr(market, "disclosure_table", disclosure_table)
    ev = TestClient(app).get("/v1/schedule").json()["events"]
    assert ev[0] == {"n": "미국 연준 기준금리 결정", "t": "오늘", "imp": 3, "kind": "macro"}
    assert ev[1]["imp"] is None and ev[1]["kind"] == "disclosure" and ev[1]["react"]["text"] == "평소의 1.6배"
    assert ev[2]["react"] == {"level": "unmeasured", "times": None, "text": "반응 측정 전"}
    assert ev[3]["imp"] == 1  # 국내 거시 일정은 팀 DB 달력 별


def test_calendar_stars_attach_to_macro_schedule(monkeypatch):
    """국내 거시 일정에 달력 별을 붙이고, 브리핑 점수는 별 × 10."""
    from datetime import date, timedelta
    from app.clients import fred, supabase
    from app.config import settings
    today = date.today()

    async def scheduled_rows(start, end, codes=None):
        return [{"date": today + timedelta(days=1), "title": "금통위", "type_code": "", "codes": [], "family": "RATE"},
                {"date": today + timedelta(days=2), "title": "통화량 발표", "type_code": "", "codes": [], "family": None}]

    async def calendar_stars():
        return {"RATE": 3}

    monkeypatch.setattr(settings, "fred_api_key", "")
    monkeypatch.setattr(settings, "supabase_url", "https://x.test")
    monkeypatch.setattr(settings, "supabase_key", "k")
    monkeypatch.setattr(settings, "supabase_demo_user_id", "demo")
    monkeypatch.setattr(supabase, "scheduled_rows", scheduled_rows)
    monkeypatch.setattr(supabase, "calendar_stars", calendar_stars)
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [])
    market.cache.clear()
    evs = asyncio.run(market._upcoming_events(7))
    assert [(e.title, e.stars) for e in evs] == [("금통위", 3), ("통화량 발표", None)]
    assert importance.schedule_score(3) == 30 and importance.schedule_score(None) == 5


def test_briefing_schedule_covers_watchlist(monkeypatch):
    """브리핑 일정은 보유 종목과 관심 종목의 공시 일정을 모두 본다."""
    fixtures.install(monkeypatch)
    seen = {}

    async def schedule(days=7, codes=None):
        seen["codes"] = codes
        return []
    monkeypatch.setattr(market, "schedule", schedule)
    from app import storage
    from app.schemas import UserSettings
    storage.save_settings("watch-sched", UserSettings(watchlist=["035720"]))
    asyncio.run(briefing.build_briefing("watch-sched", "morning", mark=False))
    assert "035720" in seen["codes"] and len(seen["codes"]) > 1


def test_my_disclosure_schedule_is_not_public(monkeypatch):
    """실서버에서 보유 종목의 공시 일정 문장은 외부 음성 서비스로 나가지 않는다. 거시 일정만이면 나가도 된다 (backend f6ff783)."""
    from app import chat, speech
    fixtures.install(monkeypatch)
    macro = ScheduleEvent(date="오늘", title="공개 확인용 금통위", stars=3)
    events = [macro, EQUITY]

    async def schedule(days=7, codes=None):
        return events

    monkeypatch.setattr(market, "schedule", schedule)
    reply = asyncio.run(chat.answer("schedule", "이번 주 일정 알려줘", None, "normal", "demo"))
    assert "키움증권 유상증자" in reply and not speech.is_public(reply)
    assert not speech.is_public(speech.schedule_speech(EQUITY))
    events = [macro]
    assert speech.is_public(asyncio.run(chat.answer("schedule", "이번 주 일정 알려줘", None, "normal", "demo")))
