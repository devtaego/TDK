"""팀 AIR DB 연결: 다가오는 국내 일정 × 내 종목 업종의 과거 반응, 기준금리."""
import asyncio
import os
from datetime import date

os.environ.setdefault("DB_PATH", "test_air.db")

from app import briefing  # noqa: E402
from app.analysis import event_impact  # noqa: E402
from app.clients import supabase  # noqa: E402
from tests.fixtures import install  # noqa: E402


def test_group_events_maps_indicator_to_spoken_title():
    rows = [{"d": date(2027, 1, 14), "case_key": "KR:BOK:RATE_DECISION:2027-01-14", "title": "한국은행 기준금리 결정 (2027-01-14)",
             "type_code": "MONETARY_POLICY.RATE_DECISION", "symbol": "039490", "sector": "증권 (거래소)", "impact_score": 3,
             "estimate_status": "ready", "sample_count": 12, "relative_reaction": 2.83, "mean_signed_car_bps": 99.8}]
    ev = supabase.group_events(rows)[0]
    assert ev["title"] == "한국은행 기준금리 결정" and ev["indicator"] == "RATE_DECISION"
    assert ev["impacts"][0]["sector"] == "증권" and ev["impacts"][0]["reaction"] == 2.83


def test_only_ready_profiles_are_spoken_with_numbers():
    ev = {"date": date(2026, 12, 31), "title": "소비자물가 발표", "impacts": [
        {"code": "035420", "sector": "IT 서비스", "stars": 3, "status": "research_prior", "samples": 1, "reaction": 1.16}]}
    s = event_impact.event_speech(ev, {"035420": "NAVER"}, today=date(2026, 12, 7))
    assert "배" not in s and "부족" in s


def test_morning_briefing_includes_kr_schedule(monkeypatch):
    install(monkeypatch)
    r = asyncio.run(briefing.build_briefing("demo", "morning", mark=False))
    assert any(i.key.startswith("krsched:") and "1.4배" in i.speech for i in r.items)


def test_schedule_importance_is_calendar_stars(monkeypatch):
    """거시 일정의 중요도 = 달력 중요도 (12-08 사용자 결정). 반응 배율로 만든 별점은 쓰지 않는다."""
    from app.analysis import importance
    assert importance.macro_importance(3) == 1.0 and importance.macro_importance(1) == 0.33
    assert importance.macro_importance(None) is None
    assert importance.schedule_score(3) == 30 and importance.schedule_score(2) == 20 and importance.schedule_score(None) == 5
    install(monkeypatch)
    r = asyncio.run(briefing.build_briefing("demo", "morning", mark=False))
    sched = {i.data["family"]: i.score for i in r.items if i.key.startswith("krsched:")}
    # 내일 국제수지(★2)보다 닷새 뒤 소비자물가(★3)를 먼저 말한다 (★2 는 7개 안에 못 들 수도 있다)
    assert "CPI" in sched and sched["CPI"] > sched.get("BOP", 0)


def test_week_card_uses_calendar_stars(monkeypatch):
    install(monkeypatch)
    from app import main
    out = asyncio.run(main.schedule())["events"]
    kr = {e["n"]: e["imp"] for e in out}
    assert kr["국제수지 발표"] == 2 and kr["소비자물가 발표"] == 3
