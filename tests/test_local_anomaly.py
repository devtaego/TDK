"""briefing 브랜치에서 가져온 테스트 (2026-12-09). 키바 자체 이상 변동 판정: 장 마감 뒤 종가로만, 시장 지수 등락을 빼고 (2026-12-08 결정)."""
import asyncio
import os

import pytest
from datetime import date, datetime

from app import briefing, clock  # noqa: E402
from app.analysis import anomaly  # noqa: E402
from app.schemas import IndexQuote  # noqa: E402
from app.services.market import MarketService, market  # noqa: E402
from tests.fixtures import install  # noqa: E402

DAYS = [f"202611{d:02d}" for d in range(2, 30)]  # 날짜 이름만 쓰므로 주말이 섞여도 상관없다


def _series(stock_moves, index_moves):
    s, i, sv, iv = [], {}, 100.0, 1000.0
    for d, a, b in zip(DAYS, stock_moves, index_moves):
        sv *= 1 + a / 100
        iv *= 1 + b / 100
        s.append((d, sv))
        i[d] = iv
    return s, i


def test_market_move_alone_is_not_an_anomaly():
    # 평소: 종목이 지수와 거의 같이 움직인다 (초과 등락 ±0.3%)
    idx = [1.0, -1.2, 0.8, -0.5, 1.5, -0.9, 0.4, -1.1, 0.7, 0.2] * 2
    stk = [m + (0.3 if k % 2 else -0.3) for k, m in enumerate(idx)]
    s, i = _series(stk, idx)
    crash = anomaly.detect_adjusted(s, i, -6.0, -5.8)       # 시장 −5.8% 날 −6.0%: 초과 −0.2%
    assert crash.adjusted and not crash.is_anomaly
    alone = anomaly.detect_adjusted(s, i, -4.0, 0.1)        # 시장은 그대로인데 혼자 −4%
    assert alone.is_anomaly and round(alone.excess, 1) == -4.1
    small = anomaly.detect_adjusted(s, i, -2.5, 0.5)        # 초과는 크지만 3% 미만
    assert not small.is_anomaly
    assert anomaly.detect_adjusted(s[:4], i, -4.0, 0.0) is None  # 표본 부족


def _patch(monkeypatch, mc="001"):
    install(monkeypatch)
    idx = [1.0, -1.2, 0.8, -0.5, 1.5, -0.9, 0.4, -1.1, 0.7, 0.2] * 2
    s, i = _series([m + (0.3 if k % 2 else -0.3) for k, m in enumerate(idx)], idx)

    async def market_code(code):
        return mc

    async def dated(code):
        return s + [("29991231", s[-1][1] * 1.07)]  # 오늘(판정 거래일) 이후 행은 빼고 본다

    async def index_daily(m):
        return i

    async def index_for(code):
        return IndexQuote(name="코스피", value=2500, change_rate=6.5)  # 시장도 +6.5%
    for k, f in dict(market_code=market_code, dated_closes=dated, index_daily=index_daily, index_for=index_for).items():
        monkeypatch.setattr(market, k, f)
    monkeypatch.setattr(market, "local_anomaly", MarketService.local_anomaly.__get__(market))


def test_local_anomaly_uses_index_and_falls_back_without_it(monkeypatch):
    _patch(monkeypatch)
    a = asyncio.run(market.local_anomaly("000660", 6.8, [100.0] * 20))
    assert a.adjusted and not a.is_anomaly          # 시장이 6.5% 오른 날 6.8%: 시장 흐름
    _patch(monkeypatch, mc=None)                      # 시장 구분을 모르면 지수를 빼지 않은 규칙
    hist = [100 * (1.01 if k % 2 else 0.99) for k in range(20)]
    a = asyncio.run(market.local_anomaly("000660", 6.8, hist))
    assert not a.adjusted and a.is_anomaly


def test_briefing_says_market_removed_and_skips_intraday(monkeypatch):
    _patch(monkeypatch)

    async def index_for(code):
        return IndexQuote(name="코스피", value=2500, change_rate=0.2)  # 시장은 조용, 종목만 +6.8%
    monkeypatch.setattr(market, "index_for", index_for)
    b = asyncio.run(briefing.build_briefing("local-adj", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert "시장 움직임을 빼고 봐도" in a.speech and "자체" not in a.speech
    assert a.data["source"] == "local" and a.data["market_adjusted"] and a.title.endswith("자체 판정")
    # 장중(10:30)에는 자체 판정을 하지 않는다
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(date.today(), datetime.min.time(), clock.KST)
                        .replace(hour=10, minute=30))
    if date.today().weekday() < 5:
        b = asyncio.run(briefing.build_briefing("local-adj2", "lunch", mark=False))
        assert not [i for i in b.items if i.kind == "anomaly"]
        assert not [x for x in asyncio.run(briefing.build_alerts("local-adj2", mark=False)) if x.kind == "anomaly"]


def test_local_anomaly_key_is_move_day_so_next_morning_does_not_realert(monkeypatch):
    """장 마감 뒤(16:10) 알린 자체 판정 이상 변동을 다음 날 아침(07:30)에 새 알림으로 다시 보내지 않는다.
    키는 움직인 거래일, 아침 문장은 '어제'."""
    import asyncio
    from datetime import date, datetime, time, timedelta
    from app import briefing, clock, storage
    from tests.fixtures import install
    install(monkeypatch)
    today = date.today()
    while today.weekday() >= 4:  # 오늘~내일이 평일인 날로 (금요일이면 다음 날이 토요일)
        today -= timedelta(days=1)
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(today, time(16, 10), clock.KST))
    storage.reset_delivered("realert")
    first = asyncio.run(briefing.build_alerts("realert", mark=True))
    keys = [a.key for a in first if a.kind == "anomaly"]
    assert keys == [f"anomaly:000660:{today.isoformat()}"]
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(today + timedelta(days=1), time(7, 30), clock.KST))
    again = asyncio.run(briefing.build_alerts("realert", mark=False))
    assert not [a for a in again if a.kind == "anomaly"]
    storage.reset_delivered("realert")
    fresh = [a for a in asyncio.run(briefing.build_alerts("realert", mark=False)) if a.kind == "anomaly"]
    assert fresh and fresh[0].key == keys[0] and "어제" in fresh[0].speech


def test_team_signal_wins_over_local(monkeypatch):
    """데이터팀 종가 판정이 있으면 그 판정으로 말하고, 키는 판정 거래일."""
    install(monkeypatch)
    row = {"symbol": "000660", "signal_id": "s1", "trade_date": date.today(), "direction": "up",
           "signal_scope": "close", "bar_time": None, "z_score": 4.2, "threshold_on": 3.5,
           "raw_return": 0.068, "excess_return": 0.051}

    async def signals(codes, days=5):
        return [row]
    monkeypatch.setattr(market, "anomaly_signals", signals)
    b = asyncio.run(briefing.build_briefing("team-anom", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert a.key == f"anomaly:000660:{date.today()}" and a.data["source"] == "team"
    assert "시장 흐름을 빼고 봐도" in a.speech and "자체" not in a.title


def test_several_moves_become_one_alert():
    from app.schemas import BriefingItem
    items = [BriefingItem(key=f"anomaly:{c}:d", kind="anomaly", title="", speech="", score=s,
                          data={"code": c, "name": n, "change_rate": r})
             for c, n, r, s in (("000660", "SK하이닉스", 6.8, 60), ("005930", "삼성전자", 4.1, 55))]
    b = briefing.bundle_anomalies(items, "2026-12-09")
    assert b.title == "보유 종목 2개 큰 움직임" and "같은 방향이라 시장 전체 흐름일 수 있어요" in b.speech
    assert b.score == 65 and b.data["merged_keys"] == ["anomaly:000660:d", "anomaly:005930:d"]


def test_bundled_alert_keeps_each_stocks_reason():
    """여러 종목을 묶은 알림에도 종목마다 근거(공시·보도)를 짧게 붙인다. 근거가 있으면 '시장 전체 흐름' 이라 하지 않는다."""
    from app.schemas import BriefingItem
    items = [BriefingItem(key=f"anomaly:{c}:d", kind="anomaly", title="", speech="", score=s,
                          data={"code": c, "name": n, "change_rate": r, "cause_short": why})
             for c, n, r, s, why in (("000660", "SK하이닉스", 6.8, 60, "HBM 수주, 이런 보도가 있었어요"),
                                     ("005930", "삼성전자", 4.1, 55, ""))]
    b = briefing.bundle_anomalies(items, "2026-12-09")
    assert "SK하이닉스 6.8% 올랐어요. HBM 수주, 이런 보도가 있었어요 삼성전자" not in b.speech
    assert "SK하이닉스 6.8% 올랐어요. HBM 수주, 이런 보도가 있었어요. 삼성전자 4.1% 올랐어요." in b.speech
    assert "시장 전체 흐름" not in b.speech


def _team_connected(monkeypatch, mc):
    """팀 판정을 읽을 수 있는 상태 (Supabase 연결, 표 권한 있음), 오늘 팀 판정은 없음."""
    from app.clients import supabase
    from app.config import settings
    _patch(monkeypatch, mc)
    for k in ("supabase_url", "supabase_key", "supabase_demo_user_id"):
        monkeypatch.setattr(settings, k, "x")
    monkeypatch.setattr(supabase, "_anomaly_denied", False)

    async def signals(codes, days=5):
        return []
    monkeypatch.setattr(market, "anomaly_signals", signals)
    monkeypatch.setattr(market, "team_judges", MarketService.team_judges.__get__(market))
    monkeypatch.setattr(market, "team_universe", _universe(set()))


def _universe(codes):
    async def f():
        return codes
    return f


def test_no_self_judgment_for_team_universe(monkeypatch):
    """코스피 보통주는 팀 판정이 정본. 그날 판정이 없으면 이상 없음으로 보고 자체 판정을 하지 않는다 (12-09).
    같은 조건에서 팀 판정 대상이 아니면 자체 판정이 나오는 것도 함께 본다 (빈 결과가 우연이 아니게)."""
    from app.clients import supabase
    from app.config import settings
    install(monkeypatch)  # 000660 +6.8%, 지수 종가 없음 → 지수를 빼지 않은 자체 판정으로 이상 변동
    for k in ("supabase_url", "supabase_key", "supabase_demo_user_id"):
        monkeypatch.setattr(settings, k, "x")
    monkeypatch.setattr(supabase, "_anomaly_denied", False)

    async def signals(codes, days=5):
        return []

    async def kospi(code):
        return "001"
    monkeypatch.setattr(market, "anomaly_signals", signals)
    monkeypatch.setattr(market, "market_code", kospi)
    monkeypatch.setattr(market, "team_judges", MarketService.team_judges.__get__(market))
    monkeypatch.setattr(market, "team_universe", _universe(set()))

    def anomalies(user):
        b = asyncio.run(briefing.build_briefing(user, "close", mark=False))
        return [i for i in b.items if i.kind == "anomaly" and i.data["code"] == "000660"]
    assert not anomalies("team-only")
    monkeypatch.setattr(supabase, "_anomaly_denied", True)  # 팀 판정을 못 읽으면 자체 판정으로 대신
    assert anomalies("team-fallback")[0].data["source"] == "local"


def test_self_judgment_outside_team_universe(monkeypatch):
    """코스닥 종목은 팀 판정 대상이 아니라 지금처럼 자체 판정한다."""
    _team_connected(monkeypatch, "101")
    assert asyncio.run(market.team_judges("000660")) is False
    assert asyncio.run(market.team_judges("005935")) is False  # 우선주 (끝자리 5)


def test_self_judgment_when_team_signals_unreadable(monkeypatch):
    """팀 판정을 읽을 수 없으면(권한 없음) 자체 판정으로 대신한다."""
    from app.clients import supabase
    _team_connected(monkeypatch, "001")
    assert asyncio.run(market.team_judges("000660")) is True
    monkeypatch.setattr(supabase, "_anomaly_denied", True)
    assert asyncio.run(market.team_judges("000660")) is False


def test_universe_table_decides_team_stocks(monkeypatch):
    """air.anomaly_universe 를 읽으면 그 목록으로 가린다 (코스피 ETF·리츠가 규칙으로 잘못 잡히지 않게)."""
    _team_connected(monkeypatch, "001")
    monkeypatch.setattr(market, "team_universe", _universe({"005930"}))
    assert asyncio.run(market.team_judges("005930")) is True
    assert asyncio.run(market.team_judges("000660")) is False  # 코스피·끝자리 0 이지만 목록에 없다


def test_local_anomaly_score_stops_at_100(monkeypatch):
    """자체 판정 세기는 팀 판정처럼 기준값(anomaly.Z_THRESHOLD)의 4배에서 멈춘다 (priority.anomaly)."""
    from app.analysis.anomaly import Anomaly
    install(monkeypatch)

    def run(z):
        async def judged(code, rate, hist=None):
            return Anomaly(z=z, daily_vol=1.0, is_anomaly=True)
        monkeypatch.setattr(market, "local_anomaly", judged)
        b = asyncio.run(briefing.build_briefing(f"cap-{z}", "close", mark=False))
        return next(i.score for i in b.items if i.kind == "anomaly" and i.data["code"] == "000660")
    assert run(6.0) < run(12.0) == run(40.0) <= 100   # 3 × 4 = 12 에서 멈춤


def test_priority_follows_portfolio():
    """같은 사건이면 많이 가진 종목이 위로. 회사 상태가 바뀌는 공시는 조금 가져도 일반 공시보다 위. 자산 요약을 넘는 항목은 없다."""
    from app.analysis import priority as p
    assert p.anomaly(5, 2.5, 0.30) > p.anomaly(5, 2.5, 0.02)
    assert p.anomaly(100, 2.5, 1.0) == 100
    assert p.disclosure(0.7, 0.30) > p.disclosure(0.7, 0.02)
    assert p.disclosure(1.0, 0.0) > p.disclosure(0.99, 1.0)
    assert p.disclosure(1.0, 1.0) < p.SUMMARY
    assert p.overseas(0.5) > p.overseas(0.0)
    assert p.macro_schedule(3, 0.4) > p.macro_schedule(3, 0.0) == 30


def test_window_is_40_days_or_what_is_there():
    """평소 변동폭은 직전 40개 등락으로. 그보다 짧으면 있는 만큼, 5개 미만이면 판정하지 않는다."""
    from app.analysis import anomaly as an
    calm = [100 * (1.01 if i % 2 else 0.99) ** 0 + (1 if i % 2 else 0) for i in range(60)]  # 하루 ±1% 안팎
    wild = [100 + (10 if i % 2 else 0) for i in range(20)]                                 # 하루 ±10% 안팎
    long = an.detect(wild + calm, 4.0)    # 앞의 큰 변동(20일)은 40일 창 밖이라 무시
    assert long.is_anomaly and len(calm) >= an.WINDOW + 1
    short = an.detect(calm[:12], 4.0)     # 11개 등락만 있어도 판정
    assert short.is_anomaly
    assert not an.detect(calm[:5], 4.0).is_anomaly  # 등락 4개: 판정 안 함
    stock = [(f"2026{i:04d}", c) for i, c in enumerate(wild + calm)]
    index = {d: 100.0 for d, _ in stock}
    assert an.detect_adjusted(stock, index, 4.0, 0.0).is_anomaly
    assert an.detect_adjusted(stock[:4], index, 4.0, 0.0) is None


def test_chat_uses_same_judgment_as_briefing(monkeypatch):
    """'하닉 이상 변동이야?' 도 브리핑·알림과 같은 판정(find_anomalies)을 쓴다. 아침에는 직전 거래일 팀 판정 (backend f6ff783)."""
    from app import chat
    from app.clients import supabase
    from app.config import settings
    install(monkeypatch)
    for k in ("supabase_url", "supabase_key", "supabase_demo_user_id"):
        monkeypatch.setattr(settings, k, "x")
    monkeypatch.setattr(supabase, "_anomaly_denied", False)
    rows = []

    async def signals(codes, days=5):
        return rows
    monkeypatch.setattr(market, "anomaly_signals", signals)
    monkeypatch.setattr(market, "team_judges", MarketService.team_judges.__get__(market))
    monkeypatch.setattr(market, "team_universe", _universe({"000660"}))
    now = datetime(2026, 12, 9, 7, 30, tzinfo=clock.KST)  # 수요일 아침 → 등락은 화요일(12-08) 것
    monkeypatch.setattr(clock, "now_kst", lambda: now)
    assert "이상 변동은 아니에요" in asyncio.run(chat.anomaly_reply("normal", "000660"))  # 팀 대상, 판정 없음
    rows.append({"symbol": "000660", "trade_date": date(2026, 12, 8), "signal_scope": "close", "z_score": 4.2,
                 "threshold_on": 3.5, "raw_return": 0.068, "excess_return": 0.051})
    reply = asyncio.run(chat.anomaly_reply("normal", "000660"))
    assert reply.startswith("어제 SK하이닉스가") and "이상 변동은 아니에요" not in reply


def test_investor_mode_says_loss_sign():
    """투자자 방식의 손익 기여는 손실이면 '마이너스' (backend f6ff783)."""
    from app import speech
    assert speech.impact_speech("investor", "삼성전자", -2.0, -150_000, 0.3).count("마이너스") == 2


def test_team_signals_are_read_from_move_day(monkeypatch):
    """알림·대화도 판정 거래일부터 읽는다: 토요일이면 금요일 판정까지 (예전엔 1일이라 못 읽었다)."""
    install(monkeypatch)
    asked = []

    async def signals(codes, days=5):
        asked.append(days)
        return []
    monkeypatch.setattr(market, "anomaly_signals", signals)
    monkeypatch.setattr(clock, "now_kst", lambda: datetime(2026, 12, 5, 10, 0, tzinfo=clock.KST))
    monkeypatch.setattr(briefing, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 12, 5))}))
    asyncio.run(briefing.find_anomalies([("000660", 1.0)]))
    assert asked == [1]  # 토요일 - 금요일 = 1일 → 금요일부터
    monkeypatch.setattr(clock, "now_kst", lambda: datetime(2026, 9, 28, 8, 0, tzinfo=clock.KST))
    monkeypatch.setattr(briefing, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 9, 28))}))
    asyncio.run(briefing.find_anomalies([("000660", 1.0)], "morning"))
    assert asked[-1] >= 5  # 추석 연휴 뒤 첫 거래일 아침: 연휴 전 마지막 거래일부터


def test_team_missed_holds_and_missing_runs(monkeypatch):
    """팀 판정 대상이라도 데이터팀이 보류했거나, 끝났어야 할 종가 판정 기록이 없으면 자체 판정으로 대신한다 (12-10).
    실행 기록 표를 못 읽으면(마이그레이션 31 전) 예전처럼 대신하지 않는다."""
    status = {}

    async def close_judgment(day):
        return status.get("v")
    monkeypatch.setattr(market, "close_judgment", close_judgment)
    K = clock.KST
    tue = date(2026, 12, 8)
    evening, night, next_morning = (datetime(2026, 12, 8, 19, 0, tzinfo=K), datetime(2026, 12, 8, 22, 5, tzinfo=K),
                                    datetime(2026, 12, 9, 8, 0, tzinfo=K))

    def missed(code, now):
        return asyncio.run(briefing._team_missed(code, tue, now))
    status["v"] = None  # 표 없음
    assert not missed("000660", night)
    status["v"] = {"ran": True, "holds": {"0220W0": "short_history"}}
    assert missed("0220W0", evening) and not missed("000660", night)
    status["v"] = {"ran": False, "holds": {}}
    assert not missed("000660", evening)  # 아직 판정 시각 전 (20:15 시작)
    assert missed("000660", night) and missed("000660", next_morning)


def test_team_stock_falls_back_when_close_judgment_did_not_run(monkeypatch):
    """종가 판정이 안 돈 다음 날 아침: 팀 대상 종목도 자체 판정으로 알려 준다 (제목에 '자체 판정')."""
    from app.clients import supabase
    from app.config import settings
    install(monkeypatch)
    for k in ("supabase_url", "supabase_key", "supabase_demo_user_id"):
        monkeypatch.setattr(settings, k, "x")
    monkeypatch.setattr(supabase, "_anomaly_denied", False)

    async def signals(codes, days=5):
        return []

    async def kospi(code):
        return "001"

    async def not_run(day):
        return {"ran": False, "holds": {}}
    monkeypatch.setattr(market, "anomaly_signals", signals)
    monkeypatch.setattr(market, "market_code", kospi)
    monkeypatch.setattr(market, "team_judges", MarketService.team_judges.__get__(market))
    monkeypatch.setattr(market, "team_universe", _universe({"000660"}))
    monkeypatch.setattr(market, "close_judgment", not_run)
    monkeypatch.setattr(clock, "now_kst", lambda: datetime(2026, 12, 9, 7, 30, tzinfo=clock.KST))
    found = asyncio.run(briefing.find_anomalies([("000660", 6.8)], "morning"))
    assert "000660" in found and not isinstance(found["000660"], dict)


def test_regular_close_ignores_after_market_bars():
    """5분봉에서 09:00~15:30 라벨 봉의 마지막 종가만 정규장 종가로 본다 (애프터마켓 16:00~20:00 봉 제외)."""
    from app.clients.kiwoom import regular_closes_from_bars
    rows = [{"cntr_tm": "20261209200000", "cur_prc": "-12000"},   # 애프터마켓 마지막 봉
            {"cntr_tm": "20261209153000", "cur_prc": "+11000"},   # 마감 동시호가
            {"cntr_tm": "20261209152000", "cur_prc": "10900"},
            {"cntr_tm": "20261208153000", "cur_prc": "10000"},
            {"cntr_tm": "20261208083000", "cur_prc": "9000"}]     # 장전
    assert regular_closes_from_bars(rows) == {"20261209": 11000.0, "20261208": 10000.0}


def test_self_judgment_uses_regular_close_not_after_market(monkeypatch):
    """현재가 등락(애프터마켓 20:00 가격)이 아니라 15:30 종가 등락으로 판정한다. 정규장 종가가 없으면 보류."""
    ms = MarketService()
    monkeypatch.setattr(clock, "now_kst", lambda: datetime(2026, 12, 9, 21, 0, tzinfo=clock.KST))

    class K:
        closes = {"20261208": 10000.0, "20261209": 10100.0}

        async def regular_closes(self, code):
            return self.closes
    ms.kiwoom = K()

    async def no_market(code):
        return None
    monkeypatch.setattr(ms, "market_code", no_market)
    hist = [10000 * (1 + 0.002 * (i % 3 - 1)) for i in range(41)]
    assert anomaly.detect(hist, 12.0).is_anomaly  # 20:00 기준 +12% 였다면 이상 변동
    assert asyncio.run(ms.regular_rate("035720", date(2026, 12, 9))) == pytest.approx(1.0)
    assert not asyncio.run(ms.local_anomaly("035720", 12.0, hist)).is_anomaly  # 15:30 기준 +1% → 아님
    K.closes = {"20261209": 10100.0}
    ms.cache.clear()
    assert asyncio.run(ms.regular_rate("035720", date(2026, 12, 9))) is None  # 직전 거래일 없음 → 보류
    assert not asyncio.run(ms.local_anomaly("035720", 12.0, hist)).is_anomaly


def test_group_indices_from_kiwoom_listing(monkeypatch):
    """종목의 업종(ka10099 upName)·규모(upSizeName)로 키움 업종 지수(ka20001)를 고른다. 코스닥은 규모 지수 없음."""
    ms = MarketService()
    asked = []

    class K:
        async def market_listing(self, tp):
            return {"0": {"005930": ("전기/전자", "대형주"), "000020": ("제약", "소형주")},
                    "10": {"247540": ("전기/전자", "중형주")}}[tp]

        async def index_quote(self, name, tp, ic):
            asked.append((tp, ic))
            return IndexQuote(name=name, value=1000.0, change_rate=1.0)
    ms.kiwoom = K()

    async def mc(code):
        return "101" if code == "247540" else "001"
    monkeypatch.setattr(ms, "market_code", mc)
    assert [g.name for g in asyncio.run(ms.group_indices("000020"))] == ["제약 업종", "코스피 소형주"]
    assert [g.name for g in asyncio.run(ms.group_indices("247540"))] == ["전기·전자 업종"]
    assert asyncio.run(ms.group_indices("999999")) == []  # 목록에 없는 종목은 추측하지 않는다
    assert ("0", "009") in asked and ("0", "004") in asked and ("1", "124") in asked
