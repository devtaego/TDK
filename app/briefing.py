"""예약 브리핑 생성.

1) 데이터 수집 → 2) 분석(영향도·이상 변동·중요도·중복) → 3) 점수로 전달 순서 결정
→ 4) 설명 방식(쉬움/일반/투자자)에 맞춰 TTS 문장 생성
"""
import asyncio
import re
from .speech import tone
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import clock, storage
from .analysis import anomaly, cause, importance, precedent, team_anomaly
from .analysis.impact import portfolio_impacts
from .schemas import BriefingItem, BriefingResponse, Mode, Slot
from .services.market import is_us, market
from .plain import easy_cause, easy_move, plain_disclosure, plain_news, spoken_disclosure
from .speech import gain, headline, krw_approx, market_rates_speech, move, pct, signed_krw

KST = ZoneInfo("Asia/Seoul")

# 시간대별로 어떤 정보를 넣을지 (기획서 5. 이용 상황 표 기준)
SLOT_KINDS: dict[str, set[str]] = {
    "morning": {"overseas", "macro", "summary", "anomaly", "disclosure", "news", "schedule"},
    # 시간대마다 성격을 다르게 (12/9: 점심·퇴근길이 같은 화면이던 것). 점심=오전 장 중 움직임, 퇴근길=하루 마감 정리+다가올 일정, 취침 전=미국 장·내일 준비
    "lunch": {"market", "summary", "impact", "anomaly", "disclosure", "news", "watch"},
    "close": {"market", "summary", "impact", "anomaly", "disclosure", "news", "watch", "schedule"},
    "night": {"overseas", "watch", "disclosure", "news", "schedule"},
    "weekend": {"weekly", "disclosure", "schedule"},
}
GREETING = {
    "morning": "좋은 아침이에요. 키바의 아침 브리핑입니다.",
    "lunch": "키바의 점심 브리핑입니다.",
    "close": "키바의 장 마감 브리핑입니다.",
    "night": "키바의 잠들기 전 브리핑입니다.",
    "weekend": "키바의 주말 브리핑입니다.",
}
MAX_ITEMS = 7

def _final(word: str) -> int:
    """마지막 글자 받침 번호 (0이면 받침 없음). 한글이 아니면 0."""
    last = word[-1] if word else ""
    return (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0


def josa(word: str, pair: str = "이가") -> str:
    """받침에 따라 이/가, 은/는 선택."""
    return word + (pair[0] if _final(word) else pair[1])


def ieyo(word: str) -> str:
    """'…이에요/예요': 받침 있으면 이에요. 숫자는 읽는 소리(영·일·삼·육·칠·팔은 받침), %는 '퍼센트'라 예요."""
    w = word.rstrip()
    c = w[-1:] if w else ""
    if c.isdigit():
        return w + ("이에요" if c in "013678" else "예요")
    if c == "%" or not ("가" <= c <= "힣"):
        return w + "예요"
    return w + ("이에요" if _final(w) else "예요")


def josa_ro(word: str) -> str:
    """로/으로 (받침 없음·ㄹ받침 → 로)."""
    f = _final(word)
    return word + ("으로" if f and f != 8 else "로")


def _end(s: str) -> str:
    s = s.strip()
    return s if s.endswith((".", "?", "!")) else s + "."


def auto_slot(now: datetime | None = None) -> Slot:
    now = now or datetime.now(KST)
    if now.weekday() >= 5:
        return "weekend"
    h = now.hour
    if h < 10:
        return "morning"
    if h < 15:
        return "lunch"
    if h < 20:
        return "close"
    return "night"


def _clean_title(t: str) -> str:
    return t.replace("ㆍ", " ").replace("(", " ").replace(")", " ").replace("  ", " ").strip()


def _when(spoken: str) -> str:
    """'모레' → '모레', '12월 9일' → '12월 9일에'"""
    return spoken if spoken in ("오늘", "내일", "모레") else f"{spoken}에"


def _signed(rate: float) -> str:
    return ("플러스 " if rate > 0 else "마이너스 " if rate < 0 else "") + pct(rate)


# ---------- 항목별 문장 ----------
def before_open(now: datetime | None = None) -> bool:
    """장이 열리기 전(평일 9시 전·주말): 시세의 등락은 지난 거래일 것. 홈 '오늘'과 같은 기준으로 말하려고 시각으로 정함."""
    now = now or datetime.now(KST)
    return clock.move_day(now) != now.astimezone(KST).date()  # 주말·휴장일(휴장일 달력)·9시 전


def summary_speech(mode: Mode, total: float, day_delta: float, profit_rate: float, slot: str, now: datetime | None = None,
                   top: tuple[str, float] | None = None) -> str:
    """내 자산 요약. 매번 같은 틀로 들리지 않게(12/9 피드백): 오늘 움직임의 성격(거의 그대로/한 종목이 끌었음)을 먼저,
    평가금액·수익률 문장은 날짜·시간대에 따라 말투를 돌린다. top = (가장 크게 움직인 보유 종목 이름, 손익)."""
    pre = before_open(now)
    when, day = ("지난 거래일 마감 기준", "지난 거래일") if pre else ("지금", "오늘")
    if mode == "easy":
        return f"{when} 갖고 계신 주식을 다 합치면 {krw_approx(total)}이에요. {day} 하루 동안 {gain(day_delta)}."
    if mode == "investor":
        return (f"총 평가 {krw_approx(total)}, {'전일' if pre else '당일'} "
                f"{'수익' if day_delta >= 0 else '손실'} {krw_approx(day_delta)}, 누적 수익률 {_signed(profit_rate)}.")
    rate = pct(profit_rate) if profit_rate >= 0 else f"마이너스 {pct(profit_rate)}"
    flat = abs(day_delta) < max(1.0, abs(total) * 0.001)
    opener = "지난 거래일에" if pre else {"close": "오늘 하루", "lunch": "오늘 지금까지"}.get(slot, "오늘")
    first = f"{opener} 계좌는 거의 그대로예요." if flat else f"{opener} 계좌는 {gain(day_delta)}."
    driver = ""
    if top and not flat and top[1] * day_delta > 0 and abs(top[1]) >= abs(day_delta) * 0.4:
        driver = f" {josa(top[0])} {'가장 많이 보탰어요' if day_delta > 0 else '가장 크게 끌어내렸어요'}."
    k = ((now or datetime.now(ZoneInfo("Asia/Seoul"))).day + len(slot)) % 3
    tail = [f" 평가금액은 {krw_approx(total)}, 전체 수익률은 {rate}예요.",
            f" 지금 평가금액은 {krw_approx(total)}이고, 전체로는 {pct(profit_rate)} {'수익' if profit_rate >= 0 else '손실'} 중이에요.",
            f" 전체 수익률 {rate}, 평가금액은 {krw_approx(total)}이에요."][k]
    return first + driver + tail


def impact_speech(mode: Mode, name: str, rate: float, delta: float, weight: float, rank: int = 0) -> str:
    """보유 종목 영향. rank 0은 비중까지 자세히, 뒤로 갈수록 짧게 (세 종목이 같은 틀로 반복되지 않게)."""
    w = round(weight * 100)
    if mode == "investor":
        return f"{name} {_signed(rate)}, 비중 {w}%, 손익 기여 {signed_krw(delta)}."
    if mode == "easy":
        if rank:
            return f"{josa(name, '은는')} {easy_move(rate)}."
        return f"{josa(name)} {easy_move(rate)}. 그래서 내 돈이 {gain(delta)}."
    if rank == 1 and abs(delta) >= 1 and abs(rate) >= 0.05:
        return f"{josa(name, '은는')} {pct(rate)} {'올라' if rate > 0 else '내려'} {krw_approx(abs(delta))}을 {'보탰어요' if delta > 0 else '깎았어요'}."
    if rank >= 2:
        return f"{josa(name, '은는')} {move(rate)}."
    return f"{josa(name)} {move(rate)}. 비중이 {w}%라 자산이 {gain(delta)}."


def anomaly_speech(mode: Mode, name: str, rate: float, a: anomaly.Anomaly, delta: float, repeated: bool) -> str:
    """키바 자체 판정 문장. '자체 판정'이라는 말은 음성에 넣지 않는다 (화면 제목에만)."""
    pre = "앞서 알려드린 대로 " if repeated else ""
    if a.adjusted:  # 시장 지수 등락(β 또는 지수 그대로)을 뺀 판정
        if mode == "easy":
            return (f"{pre}{josa(name)} 오늘 시장 전체 흐름을 빼고 봐도 평소보다 훨씬 크게 "
                    f"{'올랐어요' if rate > 0 else '떨어졌어요'}. 그래서 내 돈이 {gain(delta)}.")
        if mode == "investor":
            return (f"{pre}{name} 이상 변동, {_signed(rate)}, 지수 대비 초과 {_signed(a.excess or 0)}, "
                    f"평소 초과 변동폭 대비 {abs(a.z):.1f}배, 손익 기여 {signed_krw(delta)}.")
        return (f"{pre}{josa(name)} {move(rate)}. 시장 움직임을 빼고 봐도 평소 하루 변동폭의 약 "
                f"{abs(a.z):.1f}배로 크게 움직였어요. 자산은 {gain(delta)}.")
    if mode == "easy":
        return f"{pre}{josa(name)} 오늘 평소보다 훨씬 크게 {'올랐어요' if rate > 0 else '떨어졌어요'}. 그래서 내 돈이 {gain(delta)}."
    if mode == "investor":
        return f"{pre}{name} 이상 변동, {_signed(rate)}, 20일 변동성 대비 {abs(a.z):.1f}배, 손익 기여 {signed_krw(delta)}."
    return f"{pre}{josa(name)} {move(rate)}. 평소 하루 변동폭의 약 {abs(a.z):.1f}배로 크게 움직였어요. 자산은 {gain(delta)}."


async def find_anomalies(stocks: list[tuple[str, float]], histories: list[list[float]] | None = None,
                         slot: str = "") -> dict:
    """(종목코드, 등락률)들 중 이상 변동만 {코드: 데이터팀 판정 행(dict) 또는 자체 판정(Anomaly)} (backend 브랜치에서 옮김).
    - 데이터팀 판정(air.anomaly_signals 흐름 5 종가·흐름 6 장중)이 정본. 브리핑(slot 있음)에는 장중 판정을 넣지 않고
      알림·대화(slot '')에만 쓴다
    - 팀이 판정을 마친 종목인데 판정 행이 없으면 이상 없음 (market.team_judged)
    - 나머지는 장중에도 자체 판정: 팀 β·평소 변동폭이 있으면 β만큼 시장 영향을 빼고 3.5배 기준 (market.local_anomaly)"""
    codes = [c for c, _ in stocks]
    if not codes:
        return {}
    now = clock.now_kst()
    since = clock.prev_trading_day(now.date())  # 더 오래된 판정은 말하지 않는다
    if histories is None:
        histories = await asyncio.gather(*(market.history(c) for c in codes))
    team = await market.anomaly_signals(codes, days=(now.date() - since).days)
    day = clock.move_day(now)

    async def judge(code: str, rate: float, hist: list[float]):
        t = None if is_us(code) else team_anomaly.pick(team, code, day, slot or None, intraday=not slot)
        if t:
            return t
        if await market.team_judged(code):
            return None
        a = await market.local_anomaly(code, rate, hist)
        return a if a.is_anomaly else None
    got = await asyncio.gather(*(judge(c, r, h) for (c, r), h in zip(stocks, histories)))  # 종목마다 따로 기다리지 않게
    return {c: a for (c, _), a in zip(stocks, got) if a}


def anomaly_parts(a, mode: Mode, name: str, rate: float, delta: float, repeated: bool) -> tuple[str, float, dict]:
    """판정 하나 → (문장, 점수, 화면 data). 데이터팀 판정(dict)이면 그 문장·점수를 쓴다."""
    if isinstance(a, dict):
        return (team_anomaly.speech(a, name, mode, clock.now_kst().date()), team_anomaly.score(a),
                {"z": a.get("z_score"), "source": "team", "scope": a["signal_scope"], "bar_time": a.get("bar_time")})
    return (anomaly_speech(mode, name, rate, a, delta, repeated), 50 + abs(a.z) * 5,
            {"z": round(a.z, 2), "source": "local", "market_adjusted": a.adjusted})


def bundle_anomalies(items: list[BriefingItem], mode: Mode, today: str) -> BriefingItem:
    """여러 종목 이상 변동을 알림 하나로. 점수는 가장 큰 것 + 종목 수만큼 조금 더."""
    items = sorted(items, key=lambda x: x.score, reverse=True)
    n = len(items)
    word = {2: "두", 3: "세", 4: "네"}.get(n, str(n))
    ups = sum(1 for i in items if i.data["change_rate"] > 0)
    same = ups in (0, n)
    head = f"보유 종목 {word} 개가 평소보다 크게 움직이고 있어요."
    if same:
        head += " 같은 방향이라 시장 전체 흐름일 수 있어요."
    parts = [f"{i.data.get('name', i.data['code'])} {move(i.data['change_rate'])}" for i in items[:3]]
    speech = head + " " + ". ".join(parts) + "."
    return BriefingItem(key=f"anomaly-bundle:{today}:" + ",".join(sorted(i.data["code"] for i in items)), kind="anomaly",
                        title=f"보유 종목 {n}개 큰 움직임", score=items[0].score + 5 * (n - 1), speech=speech,
                        data={"codes": [i.data["code"] for i in items], "items": [i.data for i in items]})


def _period(label: str, d) -> str:
    """지표 기준 시점: 성장률은 'N분기', 월 지표는 'N월', 기준금리는 생략."""
    if not d or label == "기준금리":
        return ""
    return f"{(d.month - 1) // 3 + 1}분기 " if label == "경제성장률" else f"{d.month}월 "


def _weekly_speech(mode: Mode, wk_delta: float, best, worst) -> str:
    """주간: 모두 내린 주엔 '가장 덜 떨어진', 모두 오른 주엔 '가장 덜 오른'으로 (모순 문장 방지)."""
    def mv(r):
        return easy_move(r) if mode == "easy" else move(r)
    if best[0].code == worst[0].code:
        return f"이번 주 자산은 {gain(wk_delta)}. {josa(best[0].name, '은는')} 이번 주 {mv(best[1])}."
    if best[1] < 0:
        b = f"가장 덜 떨어진 종목은 {josa_ro(best[0].name)}, {mv(best[1])}"
    else:
        b = f"가장 많이 오른 종목은 {josa_ro(best[0].name)}, {mv(best[1])}"
    if worst[1] > 0:
        w = f"가장 덜 오른 종목은 {josa_ro(worst[0].name)}, {mv(worst[1])}"
    else:
        w = f"가장 많이 떨어진 종목은 {josa_ro(worst[0].name)}, {mv(worst[1])}"
    return f"이번 주 자산은 {gain(wk_delta)}. {b.rstrip('.')}. {w.rstrip('.')}."


def macro_speech(mode: Mode, rows: list[dict]) -> str:
    parts = [f"{_period(r['label'], r['period_end'])}{josa(r['label'], '은는')} {r['value']:g}%" for r in rows]
    if not parts:
        return ""
    if mode == "easy":
        return "요즘 우리나라 경제 숫자예요. " + ", ".join(parts[:-1] + [ieyo(parts[-1])]) + "."
    if mode == "investor":
        return "국내 지표, " + ", ".join(parts) + "."
    return "국내 주요 지표예요. " + ", ".join(parts[:-1] + [ieyo(parts[-1])]) + "."


def disclosure_speech(mode: Mode, name: str, title: str) -> str:
    t = spoken_disclosure(title)
    if mode == "easy":
        return f"{name}에서 {plain_disclosure(title)} 발표가 있었어요."
    if mode == "investor":
        return f"{name} 공시, {t}."
    return f"{name} 공시가 나왔어요. {ieyo(t)}."


def news_speech(mode: Mode, name: str, title: str) -> str:
    t = headline(title)
    if t.replace(" ", "").startswith(name.replace(" ", "")):  # "KT&G 뉴스, KT&G, 무역의 날…" 처럼 이름을 두 번 읽지 않게
        t = t[len(name):].lstrip(" ,.:·-") or t
    if mode == "easy":
        short = plain_news(title, name)
        return f"{name} 관련 뉴스가 있었어요. {short}." if short else f"{name} 관련 뉴스가 있었어요."
    return f"{name} 뉴스, {t}."  # 한 줄로: '○○ 소식이에요.'만 따로 떨어져 보이던 것 (12/10)


def us_open(now: datetime | None = None) -> bool:
    """미국 정규장(뉴욕 9:30~16:00, 평일) 중인지. 장중이면 값이 계속 바뀌므로 '기록했어요' 대신 '움직이고 있어요'로 말함."""
    ny = (now or datetime.now(KST)).astimezone(ZoneInfo("America/New_York"))
    m = ny.hour * 60 + ny.minute
    return ny.weekday() < 5 and 570 <= m < 960


async def _check_flow(g: dict, names: dict) -> dict:
    """시장 한눈에의 '외국인이 ○○를 가장 많이 샀/팔았어요'(ka90009)가 내 종목이면, 대화에서 쓰는 종목별 투자자 동향(ka10059)과
    방향이 맞을 때만 말한다. 두 자료의 집계 시점이 달라 '많이 팔았어요'와 '1,074억 순매수'가 같이 나오던 것 (12/10)."""
    f = dict(g.get("flow") or {})
    by_name = {v: k for k, v in names.items()}
    for key, want_buy in (("frgn_buy", True), ("frgn_sell", False)):
        nm = f.get(key)
        code = by_name.get(nm) if nm else None
        if not code:
            continue
        try:
            rows = await market.investor_flow(code)
        except Exception:
            rows = []
        v = rows[0]["frgn"] if rows else None
        if v is None or (v > 0) != want_buy or v == 0:
            f.pop(key, None)
    return {**g, "flow": f}


def _with_fomc(sp: str, slot: str, mode: Mode) -> str:
    """아침·취침 전 해외 카드: 연준 금리 결정 뒤 사흘 안이면 결과 한 줄을 붙임 (12/10)."""
    if slot not in ("morning", "night"):
        return sp
    from .clients.calendar import us_rate_brief
    line = us_rate_brief(mode=mode)
    return (_end(sp) + " " + line) if line else sp


_SEMI = {"005930": "삼성전자", "000660": "SK하이닉스", "042700": "한미반도체", "000990": "DB하이텍", "403870": "HPSP", "058470": "리노공업"}


def overseas_speech(mode: Mode, indices, slot: str, now: datetime | None = None, codes: list[str] | None = None) -> str:
    """해외 카드: 숫자만 늘어놓지 않고 '어떤 흐름이었는지'(전체 방향·기술주와 우량주 차이·크기)를 먼저 말하고, 숫자는 짧게 붙임 (12/10).
    원인(금리·실적 등)은 데이터가 없으면 지어내지 않음. 연준 결과는 _with_fomc가 따로 붙임."""
    live = us_open(now)
    head = "지금 미국 증시는" if live else ("밤사이 미국 증시는" if slot == "morning" else "지난 미국 증시는")
    rates = {i.name: i.change_rate for i in indices}
    ups = sum(1 for r in rates.values() if r > 0.05)
    downs = sum(1 for r in rates.values() if r < -0.05)
    n = len(rates)
    big = max((abs(r) for r in rates.values()), default=0)
    past = not live
    if ups == n:
        flow = ("세 지수가 모두 " if n == 3 else "주요 지수가 모두 ") + ("크게 " if big >= 1.5 else "") + ("올랐어요" if past else "오르고 있어요")
    elif downs == n:
        flow = ("세 지수가 모두 " if n == 3 else "주요 지수가 모두 ") + ("크게 " if big >= 1.5 else "") + ("떨어졌어요" if past else "내리고 있어요")
    elif big < 0.3:
        flow = "거의 제자리였어요" if past else "거의 제자리예요"
    else:
        flow = "지수마다 엇갈렸어요" if past else "지수마다 엇갈리고 있어요"
    nas = next((r for k, r in rates.items() if "나스닥" in k), None)
    dow = next((r for k, r in rates.items() if "다우" in k), None)
    style = ""
    if nas is not None and dow is not None and abs(nas - dow) >= 0.5:
        if nas > dow:
            style = "기술주 중심의 나스닥이 상대적으로 강했어요." if past else "기술주 중심의 나스닥이 상대적으로 강해요."
        else:
            style = "기술주 중심의 나스닥이 상대적으로 약했고, 전통 대형주 중심의 다우가 더 버텼어요." if past else "기술주 중심의 나스닥이 상대적으로 약하고, 다우가 더 버티고 있어요."
    semi = [_SEMI[c] for c in (codes or []) if c in _SEMI]
    link = ""
    if semi and nas is not None and abs(nas) >= 0.5:
        link = f"갖고 계신 {', '.join(semi[:2])} 같은 반도체 종목은 나스닥 기술주 흐름의 영향을 자주 받아요."
    if mode == "easy":
        return " ".join(x for x in (f"{head} {flow}.", style) if x)
    nums = ", ".join(f"{i.name} {move(i.change_rate, polite=False)}" for i in indices)
    return " ".join(x for x in (f"{head} {flow}.", style, f"{nums}.", link) if x)


# ---------- 브리핑 생성 ----------
async def build_briefing(user_id: str, slot: Slot | None = None, mark: bool = True) -> BriefingResponse:
    s = storage.get_settings(user_id)
    mode = s.mode
    slot = slot or auto_slot()
    kinds = SLOT_KINDS[slot]
    today = date.today().isoformat()

    holdings = await market.holdings()
    codes = [h.code for h in holdings]
    names = {h.code: h.name for h in holdings}
    impacts, total, day_delta = portfolio_impacts(holdings)
    weights = {i.holding.code: i.weight for i in impacts}

    histories, discs, news, indices, sched, watch_quotes, kr_sched, macro_rows = await asyncio.gather(
        asyncio.gather(*(market.history(c) for c in codes)),
        market.disclosures(codes + s.watchlist),
        market.news_for([(h.code, h.name) for h in holdings]),
        market.overseas(),
        market.schedule(),
        asyncio.gather(*(market.quote(c) for c in s.watchlist)),
        market.kr_schedule(codes),
        market.macro() if "macro" in kinds else asyncio.sleep(0, []),
    )
    rates = await market.market_rates() if "macro" in kinds else []
    glance_g = await market.market_glance() if "market" in kinds else {}
    for q in watch_quotes:
        if q:
            names.setdefault(q.code, q.name)

    items: list[BriefingItem] = []

    # 요약
    cost = sum(h.qty * h.avg_price for h in holdings) or 1.0
    profit_rate = (total / cost - 1) * 100
    if "summary" in kinds and holdings:
        items.append(BriefingItem(
            key=f"summary:{today}:{slot}", kind="summary", title="내 자산 요약", score=100,
            speech=summary_speech(mode, total, day_delta, profit_rate, slot,
                                  top=max(((i.holding.name, i.delta) for i in impacts), key=lambda x: abs(x[1]), default=None)),
            data={"total": total, "day_delta": day_delta, "profit_rate": round(profit_rate, 2)},
        ))

    # 이상 변동 (이상 종목은 영향도 항목과 합쳐 한 번만 말한다)
    anomaly_codes: set[str] = set()
    cause_disc: dict[str, BriefingItem] = {}  # 이상 변동의 원인이 공시인 종목 → 그 이상 변동 항목 (공시를 따로 또 읽지 않게)
    anomaly_keys = {f"anomaly:{c}:{today}" for c in codes}
    alerted = storage.already_delivered(user_id, list(anomaly_keys))
    if "anomaly" in kinds:
        found = await find_anomalies([(h.code, h.change_rate) for h in holdings], histories, slot)
        for imp in impacts_by_code(impacts, codes):
            h = imp.holding
            a = found.get(h.code)
            if a:
                key = f"anomaly:{h.code}:{today}"
                anomaly_codes.add(h.code)
                sp, score, extra = anomaly_parts(a, mode, h.name, h.change_rate, imp.delta, key in alerted)
                # 왜 움직였나: 오늘 공시 > 뉴스 > 시장 흐름 (확인된 근거 하나만, 단정하지 않음)
                c = cause.explain(h.change_rate, extra["z"] or 0.0, [d for d in discs if d.code == h.code],
                                  [n for n in news if n.code == h.code],
                                  [x.change_rate for x in holdings if x.code != h.code])
                if mode != "investor" or c.kind in ("disclosure", "news"):
                    sp = _end(sp) + " " + (easy_cause(c.kind, c.item.title if c.item else None, c.text, h.name) if mode == "easy" else c.text)
                item = BriefingItem(
                    key=key, kind="anomaly", title=f"{h.name} {'급등' if h.change_rate > 0 else '급락'}",
                    score=score, speech=sp,
                    data={"code": h.code, "change_rate": h.change_rate, "delta": imp.delta, "cause": c.kind, **extra},
                )
                items.append(item)
                if c.kind == "disclosure" and c.item:
                    cause_disc[h.code + c.item.title] = item

    # 자산 영향도 상위 3종목
    if "impact" in kinds:
        for rank, imp in enumerate([i for i in impacts if i.holding.code not in anomaly_codes][:3]):
            h = imp.holding
            items.append(BriefingItem(
                key=f"impact:{h.code}:{today}:{slot}", kind="impact", title=f"{h.name} {move(h.change_rate, False)}",
                score=30 + imp.share_of_move * 20,
                speech=impact_speech(mode, h.name, h.change_rate, imp.delta, imp.weight, rank),
                data={"code": h.code, "change_rate": h.change_rate, "delta": imp.delta, "weight": imp.weight},
            ))

    # 공시·뉴스 (중요도 순, 이미 전달한 건 제외)
    candidates = []
    if "disclosure" in kinds:
        candidates += [(d, "disclosure") for d in discs]
    if "news" in kinds:
        candidates += [(n, "news") for n in news]
    keyed = [(f"{kind}:{it.code}:{it.title}", it, kind) for it, kind in candidates]
    seen = storage.already_delivered(user_id, [k for k, _, _ in keyed])
    scored = sorted(
        ((importance.score(it, weights.get(it.code, 0.0)), k, it, kind) for k, it, kind in keyed if k not in seen),
        key=lambda x: x[0], reverse=True,
    )
    # 과거 같은 유형 공시 뒤 주가 반응 (상위 공시 3건만 조회)
    top_disc = [it for _, _, it, kind in scored if kind == "disclosure"][:3]
    precs = dict(zip([d.title + d.code for d in top_disc], await asyncio.gather(
        *(market.precedent(d.code, d.title, d.published or None) for d in top_disc))))
    n_disc = n_news = 0
    news_codes: set[str] = set()
    merged_keys: list[str] = []
    for sc, key, it, kind in scored:
        name = names.get(it.code) or market.name_of(it.code)  # 관심 종목 공시·뉴스도 코드(035720) 대신 이름으로
        if kind == "disclosure" and it.code + it.title in cause_disc:
            # 이미 이상 변동 항목에서 원인으로 말한 공시: 과거 반응만 그 항목에 붙이고 따로 읽지 않는다
            p = precs.get(it.title + it.code)
            host = cause_disc[it.code + it.title]
            if p:
                host.speech = _end(host.speech) + " " + precedent.speech(p, mode)
                host.data["precedent"] = p.__dict__
            merged_keys.append(key)
            continue
        if kind == "disclosure" and n_disc < 3:
            n_disc += 1
            p = precs.get(it.title + it.code)
            sp = disclosure_speech(mode, name, it.title)
            if p:
                sp = _end(sp) + " " + precedent.speech(p, mode)
            items.append(BriefingItem(key=key, kind=kind, title=f"[공시] {name}", score=20 + sc * 30, speech=sp,
                                      data={"code": it.code, "title": it.title, "url": it.url, "importance": sc,
                                            "precedent": p.__dict__ if p else None}))
        elif kind == "news" and n_news < 2 and it.code not in news_codes:  # 한 종목은 기사 하나만 (같은 내용 다른 매체 중복 방지)
            n_news += 1
            news_codes.add(it.code)
            items.append(BriefingItem(key=key, kind=kind, title=f"[뉴스] {name}", score=10 + sc * 20,
                                      speech=news_speech(mode, name, it.title),
                                      data={"code": it.code, "title": it.title, "url": it.url, "importance": sc,
                                            "desc": it.summary, "name": name}))

    # 뉴스: 제목 대신 '무슨 내용인지' 한 줄 (LLM, 3.5초·하루 상한 안에서만. 안 되면 제목 문장 그대로)
    nws = [i for i in items if i.kind == "news" and i.data.get("desc")]
    if nws:
        from .news_sum import cached_or_start
        # 브리핑을 기다리게 하지 않음: 이미 만든 요약만 쓰고, 없으면 뒤에서 만들어 두고 이번엔 제목 문장 (12/10 '너무 느려')
        sums = [cached_or_start(i.data["name"], i.data["title"], i.data["desc"], i.data.get("url") or i.key) for i in nws]
        for i, sm in zip(nws, sums):
            if sm:
                i.speech = f"{i.data['name']} 뉴스, {sm}"
                i.data["summary"] = sm
    for i in items:
        if i.kind == "news":
            i.data.pop("desc", None)
            i.data.pop("name", None)

    # 오늘의 시장 한눈에 (키움 전업종지수·테마·외국인 매매 상위). 내 자산 요약 바로 다음에
    if "market" in kinds and glance_g:
        from .analysis.glance import glance_speech
        glance_g = await _check_flow(glance_g, names)
        sp = glance_speech(glance_g, mode, set(names.values()))
        if sp:
            items.append(BriefingItem(key=f"market:{today}:{slot}", kind="market", title="오늘의 시장 한눈에", score=95,
                                      speech=sp, data=glance_g))

    # 해외 증시
    if "overseas" in kinds and indices:  # 해외 지수 데이터가 없으면 항목을 만들지 않는다
        items.append(BriefingItem(key=f"overseas:{today}:{slot}", kind="overseas", title="미국 증시", score=90,
                                  speech=_with_fomc(overseas_speech(mode, indices, slot, codes=codes), slot, mode),
                                  data={"indices": [i.model_dump() for i in indices]}))

    # 국내 주요 지표 (팀 DB에 값이 있을 때만, 아침에)
    if "macro" in kinds and (macro_rows or rates):
        sp = " ".join(x for x in (macro_speech(mode, macro_rows), market_rates_speech(rates, mode)) if x)
        items.append(BriefingItem(key=f"macro:{today}", kind="macro", title="국내 주요 지표", score=40, speech=sp,
                                  data={"items": [{**r, "period_end": str(r["period_end"])} for r in macro_rows],
                                        "rates": [{**r, "period_end": str(r["period_end"])} for r in rates]}))

    # 관심 종목
    if "watch" in kinds:  # 관심 종목: 한 카드에 종목별 오늘 등락, 크게 움직였고 오늘 공시가 있으면 그 공시 이름 (보유 중인 종목은 뺌)
        held = {h.code for h in holdings}
        wq = [q for q in watch_quotes if q and q.code not in held]
        if wq:
            big = [q for q in wq if abs(q.change_rate) >= 3]
            if mode == "easy":
                parts = [f"{josa(q.name, '은는')} {easy_move(q.change_rate)}" for q in wq[:5]]
            else:
                parts = [f"{q.name} {move(q.change_rate, False)}" for q in wq[:5]]
            # 쉬운 말은 '관심 종목은 카카오는…'처럼 조사가 겹쳐서 문장으로 나눔 (12/9)
            sp = ("관심 종목 소식이에요. " + " ".join(p + "." for p in parts)) if mode == "easy" else "관심 종목은 " + ", ".join(parts) + "."
            if not big:
                sp += " 크게 움직인 종목은 없어요."
            for q in big[:2]:
                d = next((d for d in discs if d.code == q.code), None)
                if d:
                    sp += f" {josa(q.name, '은는')} 오늘 {plain_disclosure(d.title) if mode == 'easy' else headline(d.title)} 공시가 있었어요."
            items.append(BriefingItem(key=f"watch:{today}:{slot}", kind="watch", title="관심 종목", score=30 if big else 8,
                                      speech=sp, data={"quotes": [q.model_dump() for q in wq]}))

    # 주간 변동 (주말)
    if "weekly" in kinds and holdings:
        weekly = []
        for h, hist in zip(holdings, histories):
            base = hist[-5] if len(hist) >= 5 else h.price
            weekly.append((h, (h.price / base - 1) * 100, h.qty * (h.price - base)))
        wk_delta = sum(w[2] for w in weekly)
        best = max(weekly, key=lambda w: w[1])
        worst = min(weekly, key=lambda w: w[1])
        items.append(BriefingItem(
            key=f"weekly:{today}", kind="weekly", title="이번 주 자산 변화", score=95,
            speech=_weekly_speech(mode, wk_delta, best, worst),
            data={"weekly_delta": wk_delta},
        ))

    # 일정: 국내(팀 AIR DB, 내 종목 업종의 과거 반응 포함) 먼저, 7일 안의 것만
    if "schedule" in kinds:
        from .analysis.event_impact import event_info, event_speech, pick
        held = set(names.values())
        # 다른 회사의 유상증자 납입일·상장·청약 같은 일정은 내 종목이 아니면 빼고, 경제 발표·내 종목 일정만 (12/10, 대화의 '이번 주 일정'과 같은 기준)
        corp = re.compile(r"유상증자|무상증자|납입|상장|청약|공모|배정|감자|합병|분할")
        week = [e for e in kr_sched if (e["date"] - date.today()).days <= 7
                and (not corp.search(e["title"]) or any(n in e["title"] for n in held))]
        week.sort(key=lambda e: (pick(e, codes) is None, e["date"]))  # 내 종목 업종에 과거 반응이 있는 일정 먼저
        for i, ev in enumerate(week[:2]):
            has = pick(ev, codes) is not None
            items.append(BriefingItem(key=f"krsched:{ev['case_key']}", kind="schedule", title=ev["title"],
                                      score=(30 if has else 6) - i,
                                      speech=event_speech(ev, names, mode, codes=codes),
                                      data={**ev, "date": ev["date"].isoformat()}))
        key_us = re.compile(r"연준|FOMC|금리|CPI|물가|고용|GDP")
        for i, ev in enumerate(sorted(sched, key=lambda e: (not key_us.search(e.title), str(e.date)))[:2]):  # 금리·물가·고용 같은 큰 발표 먼저
            items.append(BriefingItem(key=f"schedule:{ev.date}:{ev.title}", kind="schedule", title=ev.title,
                                      # 연준 금리 결정은 국내 증시에도 크게 영향을 주는 일정이라 항목 수 제한에 밀리지 않게
                                      score=(28 if "연준" in ev.title else 5) - i,
                                      speech=(f"{_when(ev.date)} {ev.title} 일정이 있어요. " + event_info(ev.title, mode)).strip(),
                                      data=ev.model_dump()))

    items.sort(key=lambda x: x.score, reverse=True)
    items = items[:MAX_ITEMS]
    for i in items:
        i.speech = tone(_end(i.speech), mode)
    script = " ".join([GREETING[slot], *(i.speech for i in items), "궁금한 점이 있으면 바로 물어보세요."])

    if mark:
        storage.mark_delivered(user_id, [i.key for i in items if i.kind in ("news", "disclosure", "anomaly")] + merged_keys)

    return BriefingResponse(slot=slot, generated_at=datetime.now(KST), mode=mode, items=items,
                            script=script)


def impacts_by_code(impacts, codes):
    """impacts(영향도순)를 codes 순서로 재정렬 — histories와 짝을 맞추기 위해."""
    by = {i.holding.code: i for i in impacts}
    return [by[c] for c in codes]


async def build_alerts(user_id: str, mark: bool = True) -> list[BriefingItem]:
    """중요 변화 알림: 이상 변동 + 중요 공시(0.7 이상) 중 아직 안 알린 것."""
    s = storage.get_settings(user_id)
    if not s.alerts_enabled:
        return []
    mode = s.mode
    today = date.today().isoformat()
    holdings = await market.holdings()
    impacts, _, _ = portfolio_impacts(holdings)
    codes = [h.code for h in holdings]
    weights = {i.holding.code: i.weight for i in impacts}
    histories, discs = await asyncio.gather(
        asyncio.gather(*(market.history(c) for c in codes)), market.disclosures(codes)
    )
    alerts: list[BriefingItem] = []
    found = await find_anomalies([(h.code, h.change_rate) for h in holdings], list(histories))
    for imp in impacts_by_code(impacts, codes):
        h = imp.holding
        a = found.get(h.code)
        if a:
            sp, score, extra = anomaly_parts(a, mode, h.name, h.change_rate, imp.delta, False)
            alerts.append(BriefingItem(
                key=f"anomaly:{h.code}:{today}", kind="anomaly",
                title=f"{h.name} {h.change_rate:+.1f}% 평소보다 큰 움직임", score=score, speech=sp,
                data={"code": h.code, "name": h.name, "change_rate": h.change_rate, **extra},
            ))
    names = {h.code: h.name for h in holdings}
    for d in discs:
        sc = importance.score(d, weights.get(d.code, 0.0))
        if importance.base_score(d) >= 0.7:
            name = names.get(d.code) or market.name_of(d.code)
            alerts.append(BriefingItem(key=f"disclosure:{d.code}:{d.title}", kind="disclosure",
                                       title=f"[공시] {name} {_clean_title(d.title)}", score=20 + sc * 30,
                                       speech=disclosure_speech(mode, name, d.title),
                                       data={"code": d.code, "title": d.title, "url": d.url}))
    seen = storage.already_delivered(user_id, [a.key for a in alerts])
    alerts = sorted([a for a in alerts if a.key not in seen], key=lambda x: x.score, reverse=True)
    # 같은 때 여러 종목이 크게 움직이면 알림 하나로 묶는다 (하루 알림 칸 아끼기)
    anoms = [a for a in alerts if a.kind == "anomaly"]
    if len(anoms) >= 2:
        alerts = [a for a in alerts if a.kind != "anomaly"]
        alerts.append(bundle_anomalies(anoms, mode, today))
        alerts.sort(key=lambda x: x.score, reverse=True)
    # 하루 알림은 최대 alerts_daily_max개 (기본 2). 마지막 칸은 더 큰 변동을 위해 아껴 둔다 (alert_budget).
    # 못 보낸 건 전달 표시를 하지 않아 다음 브리핑에서 들려준다
    if mark:
        alerts = [a for a in alerts if storage.claim_push(user_id, a.key, s.alerts_daily_max, a.score)]
        storage.mark_delivered(user_id, [a.key for a in alerts])
    else:
        alerts = alerts[:max(0, s.alerts_daily_max - storage.pushes_today(user_id))]
    return alerts
