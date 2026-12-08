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


def test_issuer_schedule_score_is_disclosure_stars_times_one_plus_weight():
    """내 종목 공시 일정 = 그 공시의 별점 × (1 + 보유 비중) (12-09 사용자 결정). 별점 = 3 × 공시 중요도."""
    from app.analysis import disclosure_reaction as dr, importance
    assert importance.issuer_schedule_score(1.0, 0.0) == 30  # ★3 거시 일정과 같은 자리
    assert importance.issuer_schedule_score(1.0, 0.5) == 45
    table = dr.build_table([{"type": "유상증자", "sector": "", "size": "전체", "relative": 1.6, "ci_low": 1.2, "n": 300}], [])
    w = {"039490": 0.25, "005930": 0.5}
    equity = {"case_key": "KR:KIND:1:PAY", "title": "키움증권 유상증자 납입일", "type_code": "CAPITAL.EQUITY_ISSUE",
              "targets": ["039490"], "calendar_stars": None}
    # 유상증자: 측정 칸 strong 1.6배 → 0.76 → ★2.28 × 1.25
    assert briefing._schedule_score(equity, table, w) == round(30 * 0.76 * 1.25, 2)
    meeting = {**equity, "case_key": "KR:KIND:2:MEET", "type_code": "GOVERNANCE.MEETING_VOTE", "targets": ["005930"]}
    # 주총: 측정하지 않은 공시 0.3 → ★0.9 × 1.5
    assert briefing._schedule_score(meeting, table, w) == round(30 * 0.3 * 1.5, 2)
    # 측정 표를 못 읽으면 키워드 표 (유상증자 = 상 1.0)
    assert briefing._schedule_score(equity, dr.Table(), w) == 37.5
    macro = {"case_key": "KR:MODS:CPI:x", "targets": [], "calendar_stars": 3}
    assert briefing._schedule_score(macro, table, w) == 30


def test_week_card_shows_reaction_not_stars_for_my_disclosure_schedule(monkeypatch):
    """화면 카드: 내 종목 공시 일정은 별(imp) 대신 반응도(react). 주총·IR 은 '반응 측정 전'."""
    from datetime import timedelta
    from app import main
    from app.analysis import disclosure_reaction as dr
    from app.services.market import market
    install(monkeypatch)
    t = date.today()
    evs = [{"date": t + timedelta(days=2), "case_key": "KR:KIND:1:payment_date", "title": "키움증권 유상증자 납입일",
            "type_code": "CAPITAL.EQUITY_ISSUE", "targets": ["039490"], "impacts": [], "calendar_stars": None},
           {"date": t + timedelta(days=3), "case_key": "KR:KIND:2:meeting_date", "title": "키움증권 임시주주총회",
            "type_code": "GOVERNANCE.MEETING_VOTE", "targets": ["039490"], "impacts": [], "calendar_stars": None}]

    async def kr_schedule(codes, days=45):
        return evs

    async def disclosure_table(codes):
        return dr.build_table([{"type": "유상증자", "sector": "", "size": "전체", "relative": 1.64, "ci_low": 1.2, "n": 300}], [])

    monkeypatch.setattr(market, "kr_schedule", kr_schedule)
    monkeypatch.setattr(market, "disclosure_table", disclosure_table)
    out = {e["n"]: e for e in asyncio.run(main.schedule())["events"]}
    pay = out["키움증권 유상증자 납입일"]
    assert pay["imp"] is None and pay["kind"] == "disclosure"
    assert pay["react"] == {"level": "strong", "times": 1.64, "text": "평소의 1.6배"}
    assert pay["mine"] is True  # 보유 종목이 드러나는 일정 (외부 음성 합성 금지)
    assert out["키움증권 임시주주총회"]["react"]["text"] == "반응 측정 전"


def test_week_card_uses_calendar_stars(monkeypatch):
    install(monkeypatch)
    from app import main
    out = asyncio.run(main.schedule())["events"]
    kr = {e["n"]: e["imp"] for e in out}
    assert kr["국제수지 발표"] == 2 and kr["소비자물가 발표"] == 3


def test_my_disclosure_schedule_item_is_marked_mine(monkeypatch):
    """backend 공개 문장 규칙에서 옮김 (12-09): 브리핑 일정 항목 중 내 종목 공시 일정은 data.mine=True, 거시 일정은 False."""
    from datetime import timedelta
    from app.services.market import market
    install(monkeypatch)
    t = date.today()
    mine = {"date": t + timedelta(days=1), "case_key": "KR:KIND:1:payment_date", "title": "키움증권 유상증자 납입일",
            "type_code": "CAPITAL.EQUITY_ISSUE", "targets": ["039490"], "impacts": [], "calendar_stars": None}

    async def kr_schedule(codes, days=45):
        return [mine]

    monkeypatch.setattr(market, "kr_schedule", kr_schedule)
    r = asyncio.run(briefing.build_briefing("demo", "morning", mark=False))
    it = next(i for i in r.items if i.key.startswith("krsched:KR:KIND"))
    assert it.data["mine"] is True
