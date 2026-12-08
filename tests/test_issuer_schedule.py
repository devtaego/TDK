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
        return [ScheduleEvent(date="오늘", title="미국 연준 기준금리 결정"), EQUITY, MEETING]

    async def disclosure_table(codes):
        assert codes == ["039490"]
        return TABLE

    monkeypatch.setattr(market, "schedule", schedule)
    monkeypatch.setattr(market, "disclosure_table", disclosure_table)
    ev = TestClient(app).get("/v1/schedule").json()["events"]
    assert ev[0] == {"n": "미국 연준 기준금리 결정", "t": "오늘", "imp": 3, "kind": "macro"}
    assert ev[1]["imp"] is None and ev[1]["kind"] == "disclosure" and ev[1]["react"]["text"] == "평소의 1.6배"
    assert ev[2]["react"] == {"level": "unmeasured", "times": None, "text": "반응 측정 전"}
