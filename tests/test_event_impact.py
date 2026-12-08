"""다가오는 국내 거시 일정 × 내 종목 업종의 과거 반응 (briefing 브랜치에서 가져옴, 2026-12-09)."""
import asyncio
from datetime import date

from app import briefing, speech
from app.analysis import event_impact
from app.schemas import ScheduleEvent
from app.services.market import market

from .fixtures import install

CPI = [{"code": "000660", "sector": "전기/전자", "status": "ready", "samples": 25, "reaction": 1.376},
       {"code": "005930", "sector": "전기/전자", "status": "ready", "samples": 25, "reaction": 1.376},
       {"code": "035420", "sector": "IT 서비스", "status": "research_prior", "samples": 1, "reaction": 1.163}]


def test_only_ready_profiles_are_spoken_with_numbers():
    ev = {"date": date(2026, 12, 31), "title": "소비자물가 발표", "impacts": [CPI[2]]}
    s = event_impact.event_speech(ev, {"035420": "NAVER"}, today=date(2026, 12, 7))
    assert "배" not in s and "부족" in s


def test_reaction_text_names_my_stocks_and_is_not_public():
    t = event_impact.reaction_text(CPI, {"000660": "SK하이닉스", "005930": "삼성전자"})
    assert "SK하이닉스·삼성전자가 속한 전기·전자 업종" in t and "1.4배" in t and "이번에도 그렇다는 뜻은 아니에요" in t
    assert not speech.is_public(t)  # 보유 종목이 드러나므로 외부 음성 합성으로 보내지 않는다
    assert event_impact.reaction_text([], {}) == ""


def test_morning_schedule_item_adds_sector_reaction(monkeypatch):
    install(monkeypatch)

    async def schedule(days=7, codes=None):
        return [ScheduleEvent(date="모레", title="소비자물가 발표", stars=3, impacts=CPI)]
    monkeypatch.setattr(market, "schedule", schedule)
    r = asyncio.run(briefing.build_briefing("demo", "morning", mark=False))
    s = next(i for i in r.items if i.kind == "schedule")
    assert s.score == 30 and "1.4배" in s.speech and s.speech.startswith("모레 소비자물가 발표 일정이 있어요.")
