"""briefing 브랜치에서 가져온 테스트 (2026-12-09). 키바 자체 이상 변동 판정: 시장 지수 등락을 빼고 (2026-12-08 결정)."""
import asyncio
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


def test_briefing_says_market_removed_also_intraday(monkeypatch):
    _patch(monkeypatch)

    async def index_for(code):
        return IndexQuote(name="코스피", value=2500, change_rate=0.2)  # 시장은 조용, 종목만 +6.8%
    monkeypatch.setattr(market, "index_for", index_for)
    b = asyncio.run(briefing.build_briefing("local-adj", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert "시장 움직임을 빼고 봐도" in a.speech and "자체" not in a.speech
    assert a.data["source"] == "local" and a.data["market_adjusted"] and a.title.endswith("자체 판정")
    # 장중(10:30)에도 자체 판정을 한다
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(date.today(), datetime.min.time(), clock.KST)
                        .replace(hour=10, minute=30))
    if date.today().weekday() < 5:
        b = asyncio.run(briefing.build_briefing("local-adj2", "lunch", mark=False))
        assert [i for i in b.items if i.kind == "anomaly"]
        assert [x for x in asyncio.run(briefing.build_alerts("local-adj2", mark=False)) if x.kind == "anomaly"]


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


def test_team_result_decides_only_after_it_arrives(monkeypatch):
    """대상 종목이라도 그날 팀 결과가 올라오기 전에는 자체 판정, 올라온 뒤에는 판정 행이 없으면 이상 없음.
    종목 하나를 물은 답도 같은 판정을 쓴다."""
    from app import chat
    from app.clients import supabase
    from app.config import settings
    install(monkeypatch)
    for k in ("supabase_url", "supabase_key", "supabase_demo_user_id"):
        monkeypatch.setattr(settings, k, "x")
    ran, rows, asked = set(), [], []

    async def universe():
        return {"000660"}

    async def anomaly_ran(day, scope):
        asked.append((day, scope))
        return scope in ran

    async def signals(codes, days=5):
        return rows
    monkeypatch.setattr(supabase, "anomaly_universe", universe)
    monkeypatch.setattr(supabase, "anomaly_ran", anomaly_ran)
    monkeypatch.setattr(market, "anomaly_signals", signals)

    def at(hour):
        now = datetime(2026, 12, 9, hour, 30, tzinfo=clock.KST)
        monkeypatch.setattr(clock, "now_kst", lambda: now)
        monkeypatch.setattr(market, "cache", {})
        return (asyncio.run(briefing.find_anomalies([("000660", 6.8)])).get("000660"),
                asyncio.run(chat.anomaly_reply("normal", "000660")))

    a, reply = at(10)
    assert a.is_anomaly and "크게 움직였어요" in reply
    ran.add("intraday")
    a, reply = at(10)
    assert a is None and "이상 변동은 아니에요" in reply
    assert at(18)[0].is_anomaly  # 장중 결과만 있고 종가 결과는 아직
    ran.add("close")
    assert at(18)[0] is None
    assert at(7)[0] is None and asked[-1] == (date(2026, 12, 8), "close")  # 아침에는 전 거래일 결과
    rows.append({"symbol": "000660", "trade_date": date(2026, 12, 8), "signal_scope": "close", "z_score": 4.2,
                 "threshold_on": 3.5, "raw_return": 0.068, "excess_return": 0.051})
    a, reply = at(7)
    assert a is rows[0] and reply.startswith("어제 SK하이닉스가 시장 흐름을 빼고 봐도")
    monkeypatch.setattr(market, "cache", {})
    assert asyncio.run(market.team_judged("035720")) is False  # 목록에 없는 종목


def test_team_beta_is_used_when_available(monkeypatch):
    """이마트 12-08: +10.23%, 코스피 +2.0%, β 0.363 → z 약 4.05 (데이터팀 식으로 따로 계산한 값 4.06).
    β 를 쓰면 이상 변동, β 가 없으면 지수를 그대로 빼는 규칙."""
    from app.clients import supabase
    from app.config import settings
    emart = {"beta": 0.36307, "sigma_daily": 0.0231113, "daily_median": -0.0032969}
    a = anomaly.detect_beta(emart, 10.2339, 2.0)
    assert a.is_anomaly and round(a.z, 2) == 4.05
    assert not anomaly.detect_beta(emart, 8.0, 2.0).is_anomaly       # 3.5배 미만
    calm = {"beta": 1.0, "sigma_daily": 0.004, "daily_median": 0.0}
    assert not anomaly.detect_beta(calm, 2.0, 0.0).is_anomaly        # 5배지만 3% 미만

    _patch(monkeypatch)  # 지수 +6.5%
    for k in ("supabase_url", "supabase_key", "supabase_demo_user_id"):
        monkeypatch.setattr(settings, k, "x")
    found = [{"beta": 0.2, "sigma_daily": 0.01, "daily_median": 0.0}, None]

    async def baseline(code, day):
        return found.pop(0)
    monkeypatch.setattr(supabase, "anomaly_baseline", baseline)
    for expected in (True, False):
        monkeypatch.setattr(market, "cache", {})
        assert asyncio.run(market.local_anomaly("000660", 6.8, [100.0] * 20)).is_anomaly is expected


def test_baseline_of_halted_stock_is_ignored(monkeypatch):
    from app.clients import supabase
    row = {"beta": "0.3", "sigma_daily": 0.02, "daily_median": None, "data_asof": "2026-12-04", "last_day": "2026-12-04"}

    async def get(_c, _table, _params):
        return [row]
    monkeypatch.setattr(supabase, "_get", get)
    monkeypatch.setattr(type(supabase.settings), "supabase_http", property(lambda _s: {}))
    day = date(2026, 12, 9)
    assert asyncio.run(supabase.anomaly_baseline("005930", day)) == {"beta": 0.3, "sigma_daily": 0.02, "daily_median": 0.0}
    row["last_day"] = "2026-10-28"
    assert asyncio.run(supabase.anomaly_baseline("005930", day)) is None
