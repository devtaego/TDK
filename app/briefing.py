"""예약 브리핑과 중요 알림 만들기.

1) load_context: 설정, 잔고, 이미 전달한 기록을 읽는다
2) 시간대(SLOT_KINDS)에 필요한 항목만 만든다. 항목마다 함수가 하나씩 있다 (MAKERS)
3) 점수가 높은 순으로 골라 하나의 대본으로 잇는다. 문장은 speech.py가 만든다
"""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import clock, speech, storage
from .market_calendar import last_trading_day
from .analysis import anomaly, cause, event_impact, importance, precedent, priority, team_anomaly
from .analysis.impact import Impact, portfolio_impacts, total_profit_rate
from .clients.supabase import sector_name
from .schemas import BriefingItem, BriefingResponse, NewsItem, Quote, ScheduleEvent, Slot, UserSettings
from .services.market import is_us, market

KST = ZoneInfo("Asia/Seoul")

# 시간대별로 어떤 정보를 넣을지 (기획서 5. 이용 상황 표 기준)
SLOT_KINDS: dict[str, list[str]] = {
    # 뉴스는 브리핑 항목으로 읽지 않는다 (12-09). 이상 변동의 근거(cause)로만 쓴다. 점수는 analysis/priority.py
    "morning": ["overseas", "macro", "summary", "anomaly", "disclosure", "schedule"],
    "lunch": ["summary", "anomaly", "impact", "disclosure"],
    "close": ["summary", "anomaly", "impact", "disclosure"],
    "night": ["overseas", "disclosure"],  # 관심 종목 시세 항목은 뺐다 (12-09). 관심 종목은 공시·일정 대상으로만
    "weekend": ["weekly", "disclosure", "schedule"],
}
GREETING = {
    "morning": "좋은 아침이에요. 키바 아침 브리핑입니다.",
    "lunch": "키바 점심 브리핑입니다.",
    "close": "키바 장 마감 브리핑입니다.",
    "night": "키바 잠들기 전 브리핑입니다.",
    "weekend": "키바 주말 브리핑입니다.",
}
MAX_ITEMS = 7
ALERT_SCORE = 0.7  # 이 중요도 이상인 공시만 알림으로 보낸다


# 현재 시각으로 브리핑 시간대(아침, 점심 등) 결정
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


# 지금 보이는 등락률이 어느 거래일 것인지
def trading_day(code: str, now: datetime | None = None) -> str:
    """장이 다시 열릴 때까지는 지난 거래일로 본다. 금요일 급등을 주말에 새 일처럼 또 알리지 않기 위해서다."""
    now = now or datetime.now(KST)
    if not is_us(code):  # 국내 종목: 개장 9시. 주말·공휴일·연말 휴장을 휴장일 달력(market_calendar)으로 건너뛴다
        return last_trading_day((now - timedelta(hours=9)).date()).isoformat()
    # 미국 종목: 뉴욕 9:30 개장 (한국 시간 서머타임 22:30, 아니면 23:30). 예전엔 한국 22시로 고정이라 겨울엔
    # 22:00~23:30 사이 어제 등락을 '오늘' 로 보고 다시 알릴 수 있었다 (12-10 고침)
    ny = now.astimezone(clock.NY)
    d = ny - timedelta(hours=9, minutes=30)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.date().isoformat()  # shortcut: 미국 공휴일은 모른다(한 번 더 알림), 미국 휴장일 목록이 생기면 upgrade


# ---------- 1) 항목을 만들 때 함께 쓰는 자료 ----------
@dataclass
class Context:
    user: UserSettings
    slot: str
    today: str
    delivered: set[str]  # 최근(4일, 긴 연휴면 직전 거래일부터) 이미 전달한 항목 키
    impacts: list[Impact]  # 보유 종목 (자산 영향이 큰 순)
    total: float
    day_delta: float
    watch: list[Quote]  # 관심 종목 시세
    # 종목 코드 → 이상 변동. 데이터팀 판정이면 그 행(dict), 자체 판정이면 anomaly.Anomaly
    anomalies: dict[str, "dict | anomaly.Anomaly"]
    day: str = "오늘"  # 키움 등락률이 가리키는 거래일 말 (clock.move_word: '오늘' / '어제' / '지난 금요일')

    @property
    def names(self) -> dict[str, str]:
        return {q.code: q.name for q in self.watch} | {i.holding.code: i.holding.name for i in self.impacts}

    @property
    def weights(self) -> dict[str, float]:
        return {i.holding.code: i.weight for i in self.impacts}


# 잔고와 관심 종목을 읽고, 필요하면 이상 변동도 판정
async def find_anomalies(stocks: list[tuple[str, float]], slot: str = "") -> dict:
    """(종목코드, 등락률)들 중 이상 변동만 {코드: 데이터팀 판정 행(dict) 또는 자체 판정(Anomaly)}.
    브리핑·알림과 대화("하닉 이상 변동이야?")가 같은 판정을 쓴다. 규칙 (briefing 브랜치, 2026-12-08·09 결정):
    - 데이터팀 판정(air.anomaly_signals 흐름 5 종가·흐름 6 장중)이 정본. 브리핑(slot 있음)에는 장중 판정을 넣지 않고
      알림·대화(slot '')에만 쓴다. 판정 거래일은 등락이 가리키는 거래일(clock.move_day: 아침·주말이면 직전 거래일)
    - 팀 판정 대상(코스피 보통주)은 팀 판정만 쓴다. 그날 판정이 없으면 이상 없음 (market.team_judges)
      예외 (12-10, 데이터팀 air.anomaly_runs·holds): 그 종목을 데이터팀이 그날 보류했거나, 종가 판정이 끝났어야 할
      때(판정 거래일이 지난날이거나 오늘 22시 이후)인데 그날 실행 기록이 없으면 자체 판정으로 대신한다
    - 팀 판정 대상이 아닌 국내 종목(코스닥·우선주 등)만 자체 판정, 그것도 장이 끝난 뒤 종가로만
      (장중 자체 판정은 종목당 월 2.3회, 시장 급변일에 몰림)
    - 미국 종목은 팀 판정이 없어 자체 판정"""
    codes = [c for c, _ in stocks]
    if not codes:
        return {}
    now = clock.now_kst()
    day, session_open = clock.move_day(now), team_anomaly.kr_session_open(now)
    # 판정 거래일(day)부터 읽는다. 예전엔 고정 5일(브리핑)·1일(알림·대화)이라 주말 알림·대화와 긴 연휴 뒤 아침에 그 거래일 판정을 못 읽었다
    histories, team = await asyncio.gather(asyncio.gather(*(market.history(c) for c in codes)),
                                           market.anomaly_signals(codes, days=max(1, (date.today() - day).days)))
    found: dict = {}
    for (code, rate), hist in zip(stocks, histories):
        t = None if is_us(code) else team_anomaly.pick(team, code, day, slot or None, intraday=not slot)
        if t:
            found[code] = t
            continue
        if session_open and not is_us(code):
            continue
        if await market.team_judges(code) and not await _team_missed(code, day, now):
            continue  # 팀 판정 대상인데 판정이 없으면 이상 없음 (보류·미실행이면 아래 자체 판정으로 대신)
        a = await market.local_anomaly(code, rate, hist)
        if a.is_anomaly:
            found[code] = a
    return found


CLOSE_JUDGE_DUE = time(22, 0)  # 데이터팀 종가 판정(평일 20:15 시작, 12-09 은 21:37 끝)이 끝났어야 하는 시각


async def _team_missed(code: str, day: date, now: datetime) -> bool:
    """팀 판정 대상 종목인데 그날 팀이 판정하지 못했나 (자체 판정으로 대신할 때).
    - 데이터팀이 그 종목을 보류했다 (air.anomaly_holds: 기준선 이력 부족·그날 값 없음)
    - 종가 판정이 끝났어야 하는데 그 거래일 실행 기록(air.anomaly_runs)이 없다 (PC 꺼짐·작업 실패)
    실행 기록 표를 못 읽으면(마이그레이션 31 전) False — 예전처럼 '판정 없음 = 이상 없음'."""
    status = await market.close_judgment(day)
    if status is None:
        return False
    if code in status["holds"]:
        return True
    return not status["ran"] and (day < now.date() or now.time() >= CLOSE_JUDGE_DUE)


async def load_context(user: UserSettings, delivered: set[str], slot: str, with_anomaly: bool) -> Context:
    impacts, total, day_delta = portfolio_impacts(await market.holdings())
    quotes = await asyncio.gather(*(market.quote(c) for c in user.watchlist))
    found = await find_anomalies([(i.holding.code, i.holding.change_rate) for i in impacts], slot) if with_anomaly else {}
    return Context(user, slot, date.today().isoformat(), delivered, impacts, total, day_delta,
                   [q for q in quotes if q], found, clock.move_word())


# ---------- 2) 항목 만들기 ----------
async def summary_items(c: Context) -> list[BriefingItem]:
    if not c.impacts:
        return []
    rate = total_profit_rate([i.holding for i in c.impacts])
    return [BriefingItem(
        key=f"summary:{c.today}:{c.slot}", kind="summary", title="내 자산 요약", score=priority.SUMMARY,
        speech=speech.summary_speech(c.user.mode, c.total, c.day_delta, rate, c.slot, c.day),
        data={"total": c.total, "day_delta": c.day_delta, "profit_rate": round(rate, 2)})]


# 평소보다 크게 움직인 보유 종목
async def anomaly_items(c: Context) -> list[BriefingItem]:
    """데이터팀 판정은 그 판정의 거래일로, 자체 판정은 등락이 가리키는 거래일로 키를 만든다.
    자체 판정은 화면 제목(' · 자체 판정')과 data.source='local' 에만 밝히고 음성으로는 말하지 않는다."""
    out = []
    found = [i for i in c.impacts if c.anomalies.get(i.holding.code)]
    codes = [i.holding.code for i in found]
    discs, news = await asyncio.gather(market.timed_disclosures(codes) if codes else asyncio.sleep(0, []),
                                       market.cause_news([(i.holding.code, i.holding.name) for i in found]))
    for i in c.impacts:
        h, a = i.holding, c.anomalies.get(i.holding.code)
        if not a:
            continue
        title = f"{h.name} {'급등' if h.change_rate > 0 else '급락'}"
        if isinstance(a, dict):  # 데이터팀 판정
            key = f"anomaly:{h.code}:{a['trade_date']}"
            sp = team_anomaly.speech(a, h.name, c.user.mode, date.today())
            score = priority.anomaly(a.get("z_score") or 0, a.get("threshold_on") or 3.5, i.weight)
            extra = {"z": a.get("z_score"), "source": "team", "scope": a["signal_scope"], "bar_time": a.get("bar_time"),
                     "signal": {k: str(v) if isinstance(v, date) else v for k, v in a.items()}}
        else:
            key = f"anomaly:{h.code}:{trading_day(h.code, clock.now_kst())}"
            sp = speech.anomaly_speech(c.user.mode, h.name, h.change_rate, a, i.delta, key in c.delivered,
                                       "오늘" if is_us(h.code) else c.day)
            # 팀 판정과 같은 눈금: 기준값(anomaly.Z_THRESHOLD) 대비 배수 + 보유 비중
            score, title = priority.anomaly(a.z, anomaly.Z_THRESHOLD, i.weight), title + " · 자체 판정"
            extra = {"z": round(a.z, 2), "source": "local", "market_adjusted": a.adjusted}
        # 왜 움직였나: 움직임 전에 나온 공시 > 뉴스 > 시장 흐름 > 업종·규모 흐름 (확인된 근거 하나만, 단정하지 않음)
        why = cause.explain(h.change_rate, extra["z"] or 0.0, [d for d in discs if d.code == h.code],
                            [n for n in news if n.code == h.code], await market.index_for(h.code),
                            market_removed=extra["source"] == "team" or bool(extra.get("market_adjusted")),
                            groups=await market.group_indices(h.code))
        if c.user.mode != "investor" or why.kind in ("disclosure", "disclosure_untimed", "disclosure_weak", "news"):
            sp = speech.end_sentence(sp) + " " + why.text
        extra["cause"] = why.kind
        extra["cause_text"], extra["cause_short"] = why.text, why.short  # 알림 묶음·화면이 다시 쓴다
        if why.related:  # 화면에 보여 줄 관련 보도 (원인 확정 아님)
            extra["related_news"] = [{"title": n.title, "url": n.url, "published": n.published} for n in why.related]
        if why.kind.startswith("disclosure") and why.item:  # 이 공시는 따로 또 읽지 않는다 (build_briefing 이 합친다)
            extra["cause_key"] = f"disclosure:{why.item.code}:{why.item.title}:{why.item.published}"
        out.append(BriefingItem(
            key=key, kind="anomaly", title=title, score=score, speech=sp,
            data={"code": h.code, "name": h.name, "change_rate": h.change_rate, "delta": i.delta,
                  "sector": await sector_name(h.code), **extra}))
    return out


# 자산에 영향이 큰 3종목 (이상 변동으로 이미 말한 종목은 제외)
async def impact_items(c: Context) -> list[BriefingItem]:
    return [BriefingItem(
        key=f"impact:{i.holding.code}:{c.today}:{c.slot}", kind="impact",
        title=f"{i.holding.name} {speech.move(i.holding.change_rate, False)}", score=priority.impact(i.share_of_move),
        speech=speech.impact_speech(c.user.mode, i.holding.name, i.holding.change_rate, i.delta, i.weight,
                                    "오늘" if is_us(i.holding.code) else c.day),
        data={"code": i.holding.code, "change_rate": i.holding.change_rate, "delta": i.delta, "weight": i.weight},
    ) for i in [i for i in c.impacts if i.holding.code not in c.anomalies][:3]]


# 공시·뉴스를 항목으로 (이미 전달한 건 빼고 중요한 순)
def _article_items(c: Context, articles: list[NewsItem]) -> list[BriefingItem]:
    out = []
    for n in articles:
        w = c.weights.get(n.code, 0.0)
        name, sc, base = c.names.get(n.code, n.code), importance.score(n, w), importance.base_score(n)
        is_disc = n.source == "disclosure"
        say = speech.disclosure_speech if is_disc else speech.news_speech
        out.append(BriefingItem(
            # 공시는 접수일까지 넣어, 며칠 뒤 같은 제목으로 나온 새 공시를 놓치지 않는다
            key=f"{n.source}:{n.code}:{n.title}" + (f":{n.published}" if is_disc else ""), kind=n.source, title=f"[{'공시' if is_disc else '뉴스'}] {name}",
            score=priority.disclosure(base, w) if is_disc else 10 + sc * 20, speech=say(c.user.mode, name, n.title),
            data={"code": n.code, "title": n.title, "url": n.url, "importance": sc}))
    return sorted((i for i in out if i.key not in c.delivered), key=lambda i: i.score, reverse=True)


# 보유·관심 종목 공시 3건까지. 측정한 유형이면 같은 회사 같은 유형 공시의 과거 반응을 덧붙인다
async def disclosure_items(c: Context) -> list[BriefingItem]:
    codes = [i.holding.code for i in c.impacts] + c.user.watchlist
    items = _article_items(c, await market.disclosures(codes))[:3]
    precs = await asyncio.gather(*(market.precedent(i.data["code"], i.data["title"], i.key.rsplit(":", 1)[-1] or None)
                                   for i in items))
    for i, p in zip(items, precs):
        i.data["precedent"] = p.__dict__ if p else None
        if p:
            i.data["precedent_speech"] = precedent.speech(p, c.user.mode)
            i.speech = speech.end_sentence(i.speech) + " " + i.data["precedent_speech"]
    return items


# 이상 변동의 원인으로 이미 말한 공시는 따로 읽지 않고, 과거 반응만 그 이상 변동 항목에 붙인다
def merge_cause_disclosures(items: list[BriefingItem]) -> tuple[list[BriefingItem], list[str]]:
    hosts = {i.data["cause_key"]: i for i in items if i.kind == "anomaly" and i.data.get("cause_key")}
    out, merged = [], []
    for i in items:
        host = hosts.get(i.key) if i.kind == "disclosure" else None
        if host is None:
            out.append(i)
            continue
        if i.data.get("precedent_speech"):
            host.speech = speech.end_sentence(host.speech) + " " + i.data["precedent_speech"]
            host.data["precedent"] = i.data["precedent"]
        merged.append(i.key)
    return out, merged


# 보유 종목 뉴스 2건까지
async def news_items(c: Context) -> list[BriefingItem]:
    return _article_items(c, await market.news_for([(i.holding.code, i.holding.name) for i in c.impacts]))[:2]


# 미국 증시
async def overseas_items(c: Context) -> list[BriefingItem]:
    indices = await market.overseas()
    us = sum(w for code, w in c.weights.items() if is_us(code))  # 미국 종목을 가진 만큼 위로
    zs = [abs(i.z) for i in indices if i.z is not None]  # 미국 지수가 평소보다 크게 움직인 만큼 위로 (가장 크게 움직인 지수)
    return [BriefingItem(key=f"overseas:{c.today}:{c.slot}", kind="overseas", title="미국 증시",
                         score=priority.overseas(us, max(zs) if zs else None),
                         speech=speech.overseas_speech(c.user.mode, indices),
                         data={"indices": [i.model_dump() for i in indices]})] if indices else []


# 기준금리·실업률·성장률 + 원·달러 환율·국고채
async def macro_items(c: Context) -> list[BriefingItem]:
    rows, rates = await asyncio.gather(market.macro(), market.market_rates())
    if not rows and not rates:
        return []
    sp = speech.macro_speech(rows) if rows else ""
    if rates:
        sp = (sp + " " if sp else "") + speech.public(speech.market_rates_speech(rates) + ".")
    return [BriefingItem(key=f"macro:{c.today}", kind="macro", title="국내 주요 지표", score=priority.MACRO, speech=sp,
                         data={"items": [{"label": r[0], "value": r[1], "period_end": str(r[2]) if len(r) > 2 and r[2] else None}
                                         for r in rows],
                               "rates": [{"label": n, "value": v, "unit": u} for n, v, u in rates]})]


# 한 주 동안의 자산 변화
async def weekly_items(c: Context) -> list[BriefingItem]:
    if not c.impacts:
        return []
    monday = date.today() - timedelta(days=date.today().weekday())
    weekly, skipped = [], []  # (종목 이름, 주간 등락률, 주간 손익), 시세를 못 받은 종목 이름
    for h in [i.holding for i in c.impacts]:
        # 지난주 마지막 종가와 비교한다. 미국 종목은 잔고가 원화라서 같은 달러인 시세로 등락률을 구한다 (환율 변화는 빠진다)
        q, hist = await market.quote(h.code), await market.history(h.code, monday)
        if q and hist:
            ratio = q.price / hist[-1]
            weekly.append((h.name, (ratio - 1) * 100, h.value - h.value / ratio))
        else:
            skipped.append(h.name)
    if not weekly:
        return []
    # 빠진 종목은 이름으로 (briefing 판): '키움증권은 이번 주 시세를 받지 못해 빼고 계산했어요'
    label = ", ".join(skipped[:2]) + (" 등" if len(skipped) > 2 else "")
    delta = sum(w[2] for w in weekly)
    best, worst = max(weekly, key=lambda w: w[1]), min(weekly, key=lambda w: w[1])
    return [BriefingItem(
        key=f"weekly:{c.today}", kind="weekly", title="이번 주 자산 변화", score=priority.WEEKLY,
        speech=(f"이번 주 자산은 {speech.gain(delta)}. "
                f"가장 강했던 종목은 {speech.josa_ro(best[0])}, {speech.move(best[1])}. "
                f"가장 약했던 종목은 {speech.josa_ro(worst[0])}, {speech.move(worst[1])}."
                + (f" {speech.josa(label, '은는')} 이번 주 시세를 받지 못해 빼고 계산했어요." if skipped else "")),
        data={"weekly_delta": delta})]


# 내 종목 공시 일정: 그 일정을 알린 공시의 중요도 (briefing 브랜치와 같은 값, 2026-12-09)
def issuer_base(ev: ScheduleEvent, code: str, table) -> float:
    """반응 측정 칸이 있으면 그 크기(disclosure_reaction.level_score), 없으면 기존 키워드 표(importance.base_score).
    유상증자 = 측정 칸 또는 키워드 1.0, 주총·IR = 측정하지 않은 공시 0.3."""
    from .analysis import disclosure_reaction as dr
    title = importance.ISSUER_SCHEDULE_DISCLOSURE.get(ev.type_code, ev.title)
    typ = dr.event_type(title)
    cell = table.cell(typ, code) if (typ and table) else None
    return dr.level_score(cell) if cell else importance.base_score(NewsItem(code=code, title=title, source="disclosure"))


def issuer_reaction(ev: ScheduleEvent, table) -> dict:
    """화면 '이번 주 일정' 카드용 공시 반응도 (별 대신). level: strong/weak/none, 측정하지 않은 유형은 'unmeasured'."""
    from .analysis import disclosure_reaction as dr
    rank = {"strong": 2, "weak": 1, "none": 0}
    typ = dr.event_type(importance.ISSUER_SCHEDULE_DISCLOSURE.get(ev.type_code, ev.title))
    cells = [x for x in (table.cell(typ, c) for c in ev.codes) if x] if (typ and table) else []
    best = max(cells, key=lambda x: (rank[x.level], x.relative or 0), default=None)
    if best is None:
        return {"level": "unmeasured", "times": None, "text": "반응 측정 전"}
    if best.level == "none":
        text = "평소와 비슷"  # 구간이 1 을 넘지 못했다: 배수를 보이면 근거 없이 커 보인다
    elif best.relative:
        text = f"평소의 {dr.times_text(best.relative)}"
    else:  # 규모를 몰라 칸을 못 고름 (자사주 유형)
        text = "평소보다 크게" if best.level == "strong" else "평소보다 조금 더"
    return {"level": best.level, "times": best.relative, "text": text}


# 가까운 경제 일정 2건 (보유·관심 종목의 공시 일정 포함). 거시 일정은 달력 별 × 10 × (1 + 반응 업종 보유 비중), 내 종목 공시 일정은 그 공시의 별점 × (1 + 보유 비중) × 10
async def schedule_items(c: Context) -> list[BriefingItem]:
    evs = await market.schedule(codes=list(dict.fromkeys([i.holding.code for i in c.impacts] + c.user.watchlist)))
    mine = sorted({code for ev in evs for code in ev.codes})
    table = await market.disclosure_table(mine) if mine else None
    weights = {i.holding.code: i.weight for i in c.impacts}

    def exposed(ev: ScheduleEvent) -> float:
        hit = {i["code"] for i in event_impact.ranked({"impacts": ev.impacts})
               if i["status"] == "ready" and i["reaction"] >= event_impact.TWO_STAR_MULTIPLE}
        return sum(weights.get(code, 0.0) for code in hit)

    def score(ev: ScheduleEvent) -> float:
        if not ev.codes:  # 거시 일정: 달력 별 × 10 × (1 + 과거에 뚜렷이 반응한 업종의 내 보유 비중)
            return priority.macro_schedule(ev.stars, exposed(ev))
        return max(importance.issuer_schedule_score(issuer_base(ev, code, table), weights.get(code, 0.0))
                   for code in ev.codes)

    ranked = sorted(evs, key=lambda ev: -score(ev))[:2]  # 점수가 같으면 날짜 순 (안정 정렬)

    def say(ev: ScheduleEvent) -> str:  # 거시 일정이면 내 종목 업종의 과거 반응을 덧붙인다
        extra = event_impact.reaction_text(ev.impacts, c.names, c.user.mode) if ev.impacts else ""
        return speech.schedule_speech(ev) + (" " + extra if extra else "")
    return [BriefingItem(key=f"schedule:{ev.date}:{ev.title}", kind="schedule", title=ev.title, score=score(ev) - n,
                         speech=say(ev), data=ev.model_dump())
            for n, ev in enumerate(ranked)]


MAKERS = {
    "summary": summary_items, "anomaly": anomaly_items, "impact": impact_items, "disclosure": disclosure_items,
    "news": news_items, "overseas": overseas_items, "macro": macro_items,
    "weekly": weekly_items, "schedule": schedule_items,
}


# ---------- 3) 브리핑과 알림 ----------
async def build_briefing(user_id: str, slot: Slot | None = None, mark: bool = True) -> BriefingResponse:
    slot = slot or auto_slot()
    kinds = SLOT_KINDS[slot]
    # 저장소가 잠시 안 되면 기본 설정으로라도 브리핑은 들려준다
    user = await asyncio.to_thread(storage.or_default, UserSettings(), storage.get_settings, user_id)
    delivered = await asyncio.to_thread(storage.or_default, set(), storage.delivered_keys, user_id)
    c = await load_context(user, delivered, slot, "anomaly" in kinds)

    made = await asyncio.gather(*(MAKERS[k](c) for k in kinds))
    items, merged = merge_cause_disclosures([i for group in made for i in group])
    items = sorted(items, key=lambda i: i.score, reverse=True)[:MAX_ITEMS]
    script = " ".join([GREETING[slot], *(i.speech for i in items), "궁금한 점이 있으면 바로 물어보세요."])
    if mark:
        keys = [i.key for i in items if i.kind in ("news", "disclosure", "anomaly")] + merged
        await asyncio.to_thread(storage.or_default, None, storage.mark_delivered, user_id, keys)
    return BriefingResponse(slot=slot, generated_at=datetime.now(KST), mode=user.mode, items=items, script=script)


# 중요 변화 알림: 보유 종목의 이상 변동과 중요 공시 중 아직 안 알린 것
async def build_alerts(user_id: str, mark: bool = True) -> list[BriefingItem]:
    # 여기서는 or_default를 쓰지 않는다. 알림을 꺼둔 사람에게 보내거나 같은 알림을 반복하면 안 된다
    user = await asyncio.to_thread(storage.get_settings, user_id)
    if not user.alerts_enabled:
        return []
    user.watchlist = []  # 알림은 보유 종목만
    c = await load_context(user, await asyncio.to_thread(storage.delivered_keys, user_id), "", True)

    moves = [i for i in await anomaly_items(c) if i.key not in c.delivered]
    for i in moves:
        i.title = f"{c.names[i.data['code']]} {i.data['change_rate']:+.1f}% 평소보다 큰 움직임" \
            + (" · 자체 판정" if i.data["source"] == "local" else "")
    important = [d for d in await market.disclosures(list(c.names)) if importance.base_score(d) >= ALERT_SCORE]
    discs = _article_items(c, important)
    for i in discs:
        i.title += " " + speech.clean_title(i.data["title"])

    alerts = sorted(merge_disclosures(moves + discs), key=lambda i: i.score, reverse=True)
    # 같은 때 여러 종목이 크게 움직이면 알림 하나로 묶는다 (하루 알림 칸 아끼기)
    anoms = [a for a in alerts if a.kind == "anomaly"]
    if len(anoms) >= 2:
        alerts = sorted([a for a in alerts if a.kind != "anomaly"] + [bundle_anomalies(anoms, c.today)],
                        key=lambda i: i.score, reverse=True)
    # 하루 알림은 최대 alerts_daily_max개 (기본 2). 못 보낸 건 전달 표시를 하지 않아 다음 브리핑에서 들려준다
    if mark:
        alerts = [a for a in alerts if await asyncio.to_thread(storage.claim_push, user_id, a.key, user.alerts_daily_max)]
        await asyncio.to_thread(storage.mark_delivered, user_id,
                                [k for a in alerts for k in (a.key, *a.data.get("merged_keys", []))])
    elif user.alerts_daily_max:
        left = user.alerts_daily_max - await asyncio.to_thread(storage.pushes_today, user_id)
        alerts = alerts[:max(0, left)]
    return alerts


# 같은 종목의 이상 변동과 중요 공시는 알림 하나로 (2026-12-08 사용자 결정: 하루 알림 칸 아끼기)
def merge_disclosures(alerts: list[BriefingItem]) -> list[BriefingItem]:
    """이상 변동 문장이 이미 그 공시를 원인으로 말했으면 그대로 두고, 아니면 '공시도 나왔어요' 를 붙인다.
    합친 공시 키는 data.merged_keys 에 남겨 알림을 보낼 때 같이 전달 표시한다."""
    hosts = {a.data["code"]: a for a in alerts if a.kind == "anomaly"}
    out = []
    for a in alerts:
        host = hosts.get(a.data.get("code")) if a.kind == "disclosure" else None
        if host is None:
            out.append(a)
            continue
        if host.data.get("cause_key") != a.key:
            name = host.data.get("name") or a.data["code"]
            host.speech = speech.end_sentence(host.speech) + f" {name}에서 {speech.clean_title(a.data['title'])} 공시도 나왔어요."
        host.score = max(host.score, a.score)
        host.data.setdefault("merged_keys", []).append(a.key)
        host.data.setdefault("disclosures", []).append({"title": a.data["title"], "url": a.data["url"]})
    return out


# 여러 종목 이상 변동을 알림 하나로. 점수는 가장 큰 것 + 종목 수만큼 조금 더
def bundle_anomalies(items: list[BriefingItem], today: str) -> BriefingItem:
    items = sorted(items, key=lambda x: x.score, reverse=True)
    n = len(items)
    ups = sum(1 for i in items if i.data["change_rate"] > 0)
    head = f"보유 종목 {({2: '두', 3: '세', 4: '네'}.get(n, str(n)))} 개가 평소보다 크게 움직이고 있어요."
    own = any(i.data.get("cause_short") for i in items)  # 종목마다 따로 근거(공시·보도)가 있으면 시장 흐름이라 하지 않는다
    if ups in (0, n) and not own:
        head += " 같은 방향이라 시장 전체 흐름일 수 있어요."
    # 종목마다 짧은 이유 (cause.Cause.short). 없으면 등락만
    parts = [speech.end_sentence(f"{i.data.get('name', i.data['code'])} {speech.move(i.data['change_rate'])}")
             + (" " + i.data["cause_short"] if i.data.get("cause_short") else "") for i in items[:3]]
    return BriefingItem(key=f"anomaly-bundle:{today}:" + ",".join(sorted(i.data["code"] for i in items)), kind="anomaly",
                        title=f"보유 종목 {n}개 큰 움직임", score=items[0].score + 5 * (n - 1),
                        speech=head + " " + " ".join(speech.end_sentence(p) for p in parts),
                        data={"codes": [i.data["code"] for i in items], "items": [i.data for i in items],
                              "merged_keys": [k for i in items for k in (i.key, *i.data.get("merged_keys", []))]})
