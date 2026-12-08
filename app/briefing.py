"""예약 브리핑 생성.

1) 데이터 수집 → 2) 분석(영향도·이상 변동·중요도·중복) → 3) 점수로 전달 순서 결정
→ 4) 설명 방식(쉬움/일반/투자자)에 맞춰 TTS 문장 생성
"""
import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import clock, storage
from .analysis import anomaly, cause, importance, precedent, team_anomaly
from .analysis.impact import portfolio_impacts
from .schemas import BriefingItem, BriefingResponse, Mode, NewsItem, Slot
from .services.market import market
from .speech import disclosure_title, gain, headline, krw_approx, market_rates_speech, move, pct, signed_krw

KST = ZoneInfo("Asia/Seoul")

# 시간대별로 어떤 정보를 넣을지 (기획서 5. 이용 상황 표 기준)
SLOT_KINDS: dict[str, set[str]] = {
    "morning": {"overseas", "macro", "summary", "anomaly", "disclosure", "news", "schedule"},
    "lunch": {"summary", "impact", "anomaly", "disclosure", "news"},
    "close": {"summary", "impact", "anomaly", "disclosure", "news"},
    "night": {"overseas", "watch", "disclosure", "news"},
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

# 쉬움 모드에서 공시 제목 뒤에 붙일 풀이
EASY_EXPLAIN = {
    "공급계약": "큰 판매 계약을 맺었다는 뜻이에요.",
    "타법인주식": "다른 회사의 지분을 사기로 했다는 뜻이에요.",
    "유상증자": "새 주식을 발행해 돈을 모은다는 뜻이에요. 기존 주주의 지분 비율이 줄 수 있어요.",
    "무상증자": "주주에게 주식을 공짜로 더 나눠준다는 뜻이에요.",
    "자기주식취득": "회사가 자기 주식을 사들인다는 뜻이에요.",
    "잠정실적": "아직 확정 전인 실적을 먼저 알렸다는 뜻이에요.",
    "배당": "주주에게 이익을 나눠준다는 뜻이에요.",
    "기업설명회": "회사가 투자자에게 사업 내용을 설명하는 자리를 연다는 뜻이에요.",
}


def _final(word: str) -> int:
    """마지막 글자 받침 번호 (0이면 받침 없음). 한글이 아니면 0."""
    last = word[-1] if word else ""
    return (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0


def josa(word: str, pair: str = "이가") -> str:
    """받침에 따라 이/가, 은/는 선택."""
    return word + (pair[0] if _final(word) else pair[1])


def josa_ro(word: str) -> str:
    """로/으로 (받침 없음·ㄹ받침 → 로)."""
    f = _final(word)
    return word + ("으로" if f and f != 8 else "로")


def _end(s: str) -> str:
    s = s.strip()
    return s if s.endswith((".", "?", "!")) else s + "."


def week_change(series: list[tuple[str, float]], today: date) -> float | None:
    """이번 주 주가 변화율(%) = 이번 주 마지막 종가 / 지난주 마지막 종가 - 1.
    주말에는 막 끝난 주(월~금)를 본다. 이번 주 종가나 지난주 종가가 없으면 None (지어내지 않는다).
    종가는 그 종목 통화 그대로 (미국 종목은 달러끼리) 비교한다."""
    monday = (today - timedelta(days=today.weekday())).strftime("%Y%m%d")
    end_day = today.strftime("%Y%m%d")
    before = [c for d, c in series if d < monday]
    within = [c for d, c in series if monday <= d <= end_day]
    if not before or not within or not before[-1]:
        return None
    return (within[-1] / before[-1] - 1) * 100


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


_clean_title = disclosure_title


def _when(spoken: str) -> str:
    """'모레' → '모레', '12월 9일' → '12월 9일에'"""
    return spoken if spoken in ("오늘", "내일", "모레") else f"{spoken}에"


def _signed(rate: float) -> str:
    return ("플러스 " if rate > 0 else "마이너스 " if rate < 0 else "") + pct(rate)


# ---------- 항목별 문장 ----------
def _on(day: str, text: str) -> str:
    """'오늘' 은 말하지 않던 기존 문장은 그대로 두고, 다른 날이면 앞에 붙인다."""
    return text if day == "오늘" else f"{day} {text}"


def summary_speech(mode: Mode, total: float, day_delta: float, profit_rate: float, slot: str, day: str = "오늘") -> str:
    """day: 등락이 가리키는 거래일 (clock.move_word). 슬롯이 아니라 시각으로 정한다
    (월요일 아침엔 금요일, 09~10시 morning 슬롯엔 이미 오늘 장)."""
    when = "지금" if day == "오늘" else f"{day} 마감 기준"
    if mode == "easy":
        pr = f"산 가격보다 {pct(profit_rate)} {'올라 있어요' if profit_rate >= 0 else '내려 있어요'}"
        return f"{when} 보유하신 주식은 모두 {krw_approx(total)}이에요. {day} 하루 {gain(day_delta)}. 전체로 보면 {pr}."
    if mode == "investor":
        return (f"총 평가 {krw_approx(total)}, {'당일' if day == '오늘' else '전 거래일'} "
                f"{'수익' if day_delta >= 0 else '손실'} {krw_approx(day_delta)}, 누적 수익률 {_signed(profit_rate)}.")
    rate = pct(profit_rate) if profit_rate >= 0 else f"마이너스 {pct(profit_rate)}"
    return f"{when} 총 평가금액은 {krw_approx(total)}이고, {day} {gain(day_delta)}. 전체 수익률은 {rate}예요."


def impact_speech(mode: Mode, name: str, rate: float, delta: float, weight: float, day: str = "오늘") -> str:
    w = round(weight * 100)
    if mode == "easy":
        return f"{josa(name)} {_on(day, move(rate))}. 이 종목 때문에 자산이 {gain(delta)}."
    if mode == "investor":
        return f"{_on(day, name)} {_signed(rate)}, 비중 {w}%, 손익 기여 {signed_krw(delta)}."
    return f"{josa(name)} {_on(day, move(rate))}. 비중이 {w}%라 자산이 {gain(delta)}."


def anomaly_speech(mode: Mode, name: str, rate: float, a: anomaly.Anomaly, delta: float, repeated: bool,
                   day: str = "오늘") -> str:
    pre = "앞서 알려드린 대로 " if repeated else ""
    if a.adjusted:  # 시장 지수 등락을 뺀 판정
        if mode == "easy":
            return (f"{pre}{josa(name)} {day} 시장 전체 흐름을 빼고 봐도 평소보다 훨씬 크게 움직였어요. {move(rate)}. "
                    f"자산은 {gain(delta)}.")
        if mode == "investor":
            return (f"{pre}{_on(day, name)} 이상 변동, {_signed(rate)}, 지수 대비 초과 {_signed(a.excess)}, "
                    f"20일 초과 변동성 대비 {abs(a.z):.1f}배, 손익 기여 {signed_krw(delta)}.")
        return (f"{pre}{josa(name)} {_on(day, move(rate))}. 시장 움직임을 빼고 봐도 평소 하루 변동폭의 약 "
                f"{abs(a.z):.1f}배로 크게 움직였어요. 자산은 {gain(delta)}.")
    if mode == "easy":
        return (f"{pre}{josa(name)} {day} 평소보다 훨씬 크게 움직였어요. {move(rate)}. "
                f"보통 하루에 {a.daily_vol:.1f}% 정도 움직이는 종목이에요. 자산은 {gain(delta)}.")
    if mode == "investor":
        return f"{pre}{_on(day, name)} 이상 변동, {_signed(rate)}, 20일 변동성 대비 {abs(a.z):.1f}배, 손익 기여 {signed_krw(delta)}."
    return f"{pre}{josa(name)} {_on(day, move(rate))}. 평소 하루 변동폭의 약 {abs(a.z):.1f}배로 크게 움직였어요. 자산은 {gain(delta)}."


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
    parts = [f"{i.data.get('name', i.data['code'])} {move(i.data['change_rate'])}"
             + (f", {i.data['disclosure_labels'][0]} 공시가 있었어요" if i.data.get("disclosure_labels") else "")
             for i in items[:3]]
    speech = head + " " + ". ".join(parts) + "."
    return BriefingItem(key=f"anomaly-bundle:{today}:" + ",".join(sorted(i.data["code"] for i in items)), kind="anomaly",
                        title=f"보유 종목 {n}개 큰 움직임", score=items[0].score + 5 * (n - 1), speech=speech,
                        data={"codes": [i.data["code"] for i in items], "items": [i.data for i in items],
                              "merged_keys": [k for i in items for k in (i.key, *i.data.get("merged_keys", []))]})


def _period(label: str, d) -> str:
    """지표 기준 시점: 성장률은 'N분기', 월 지표는 'N월', 기준금리는 생략."""
    if not d or label == "기준금리":
        return ""
    return f"{(d.month - 1) // 3 + 1}분기 " if label == "경제성장률" else f"{d.month}월 "


def macro_speech(mode: Mode, rows: list[dict]) -> str:
    parts = [f"{_period(r['label'], r['period_end'])}{r['label']} {r['value']:g}%" for r in rows]
    if mode == "easy":
        return "요즘 우리나라 경제 지표예요. " + ", ".join(parts) + "이에요."
    return "국내 주요 지표, " + ", ".join(parts) + "."


def disclosure_speech(mode: Mode, name: str, title: str) -> str:
    t = _clean_title(title)
    if mode == "easy":
        extra = next((v for k, v in EASY_EXPLAIN.items() if k in title.replace(" ", "")), "")
        return f"{name}에서 공시가 나왔어요. {t}. {extra}".strip()
    if mode == "investor":
        return f"{name} 공시, {t}."
    return f"{name} 공시가 나왔어요. {t}입니다."


def news_speech(mode: Mode, name: str, title: str) -> str:
    t = headline(title)
    if t.replace(" ", "").startswith(name.replace(" ", "")):  # "KT&G 뉴스, KT&G, 무역의 날…" 처럼 이름을 두 번 읽지 않게
        t = t[len(name):].lstrip(" ,.:·-") or t
    return f"{name} 소식이에요. {t}." if mode != "investor" else f"{name} 뉴스, {t}."


# 프리마켓에 말하지 않는 지수 (추종 ETF 거래가 거의 없다). 달러(UUP)는 이 브랜치에 아직 없지만 같은 규칙이다
PREMARKET_SILENT = {"다우", "달러"}


def overseas_speech(mode: Mode, indices, slot: str, now: datetime | None = None) -> str:
    """미국 정규장이 열려 있을 때만 '지금'. 그 밖에는 마지막으로 끝난 장의 값이다
    (밤 브리핑 20~23시는 겨울엔 정규장 전이라, 아침에 들은 '밤사이' 값과 같다)."""
    session = clock.us_session_at(now or clock.now_kst())
    live = session == "regular"
    if session == "pre":
        # 프리마켓엔 다우(DIA)·달러(UUP) 시세를 아예 말하지 않는다: 추종 ETF 거래가 거의 없어 말할 값이 없다
        # (사용자 결정 2026-12-09). 날짜가 붙은 지난 종가(FRED)는 거래량과 무관하니 그대로 둔다
        indices = [i for i in indices if not (i.as_of is None and i.name in PREMARKET_SILENT)]
    if live and any(i.as_of is None for i in indices):  # FRED 처럼 날짜가 붙은 값은 지난 종가라 '지금' 에 섞지 않는다
        indices = [i for i in indices if i.as_of is None]
    if not indices:
        return ""
    head = "미국 증시는 지금" if live else "밤사이 미국 증시는" if slot == "morning" else "최근 마감한 미국 증시는"
    parts = [f"{i.name} {move(i.change_rate, polite=False)}" for i in indices]
    if mode == "easy":
        ups = sum(1 for i in indices if i.change_rate > 0)
        tone = "대체로 올랐어요" if ups > len(indices) / 2 else "대체로 내렸어요" if ups < len(indices) / 2 else "혼조세예요"
        return f"{head} {tone}. " + ", ".join(parts) + "을 기록했어요."
    return f"{head} " + ", ".join(parts) + "을 기록했어요."


def issuer_items(ev: dict, table) -> list[NewsItem]:
    """공시 일정에 걸린 내 종목마다, 그 일정을 알린 공시를 반응 측정 칸과 맞춘 NewsItem."""
    from .analysis import disclosure_reaction as dr
    title = importance.ISSUER_SCHEDULE_DISCLOSURE.get(ev.get("type_code") or "", ev["title"])
    out = []
    for code in ev.get("targets") or []:
        item = NewsItem(code=code, title=title, source="disclosure")
        out.append(dr.enrich(item, table) if table is not None else item)
    return out


def issuer_reaction(ev: dict, table) -> dict:
    """화면 '이번 주 일정' 카드용 공시 반응도. 별 대신 '평소보다 몇 배 움직였나' 를 보인다.
    level: strong/weak/none, 측정하지 않은 유형(주총·IR)은 'unmeasured'."""
    items = issuer_items(ev, table)
    rank = {"strong": 2, "weak": 1, "none": 0}
    best = max(items, key=lambda i: (rank.get(i.reaction_level, -1), i.typical or 0), default=None)
    if best is None or not best.reaction_level:
        return {"level": "unmeasured", "times": None, "text": "반응 측정 전"}
    from .analysis.disclosure_reaction import times_text
    if best.reaction_level == "none":
        text = "평소와 비슷"  # 구간이 1 을 넘지 못했다: 배수를 보이면 근거 없이 커 보인다
    elif best.typical:
        text = f"평소의 {times_text(best.typical)}"
    else:  # 규모를 몰라 칸을 못 고름 (자사주 유형)
        text = "평소보다 크게" if best.reaction_level == "strong" else "평소보다 조금 더"
    return {"level": best.reaction_level, "times": best.typical, "text": text}


def _schedule_score(ev: dict, table, weights: dict[str, float]) -> float:
    """국내 일정 하나의 브리핑 점수. 공시 일정은 걸린 내 종목 중 가장 높은 값."""
    if not ev.get("targets"):
        return importance.schedule_score(ev.get("calendar_stars"))
    return max(importance.issuer_schedule_score(importance.base_score(i), weights.get(i.code, 0.0))
               for i in issuer_items(ev, table))


# ---------- 브리핑 생성 ----------
async def build_briefing(user_id: str, slot: Slot | None = None, mark: bool = True) -> BriefingResponse:
    s = storage.get_settings(user_id)
    mode = s.mode
    slot = slot or auto_slot()
    kinds = SLOT_KINDS[slot]
    today = date.today().isoformat()
    day = clock.move_word()  # 키움 등락률이 가리키는 거래일 ('오늘' / 아침·주말 '어제'·'지난 금요일')

    holdings = await market.holdings()
    codes = [h.code for h in holdings]
    names = {h.code: h.name for h in holdings}
    impacts, total, day_delta = portfolio_impacts(holdings)
    weights = {i.holding.code: i.weight for i in impacts}

    histories, discs, news, indices, sched, watch_quotes, kr_sched, macro_rows, team_rows, rates = await asyncio.gather(
        asyncio.gather(*(market.history(c) for c in codes)),
        market.timed_disclosures(codes + s.watchlist),
        market.news_for([(h.code, h.name) for h in holdings]),
        market.overseas(),
        market.schedule(),
        asyncio.gather(*(market.quote(c) for c in s.watchlist)),
        market.kr_schedule(codes),
        market.macro() if "macro" in kinds else asyncio.sleep(0, []),
        market.anomaly_signals(codes, days=5),
        market.kr_market_rates() if "macro" in kinds else asyncio.sleep(0, []),
    )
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
            speech=summary_speech(mode, total, day_delta, profit_rate, slot, day),
            data={"total": total, "day_delta": day_delta, "profit_rate": round(profit_rate, 2)},
        ))

    # 이상 변동 (이상 종목은 영향도 항목과 합쳐 한 번만 말한다)
    anomaly_codes: set[str] = set()
    cause_disc: dict[str, BriefingItem] = {}  # 이상 변동의 원인이 공시인 종목 → 그 이상 변동 항목 (공시를 따로 또 읽지 않게)
    # 이상 변동 키는 '움직인 거래일' 로 (데이터팀 판정 키 trade_date 와 같은 기준). 오늘 날짜로 하면
    # 어제 장 마감 뒤 알린 움직임을 다음 날 아침에 새 일로 다시 알린다
    move_day = clock.move_day(clock.now_kst()).isoformat()
    anomaly_keys = {f"anomaly:{c}:{move_day}" for c in codes}
    alerted = storage.already_delivered(user_id, list(anomaly_keys))
    if "anomaly" in kinds:
        session_open = team_anomaly.kr_session_open(clock.now_kst())
        for imp, hist in zip(impacts_by_code(impacts, codes), histories):
            h = imp.holding
            # 데이터팀 종가 판정(흐름 5)이 정본. 없을 때만 서버 자체 규칙(장 마감 뒤)으로 대신한다.
            # 장중 판정(흐름 6, 5분봉)은 브리핑에 넣지 않는다 — 실시간 알림(/v1/stream, /v1/alerts)으로만 보낸다.
            t = team_anomaly.pick(team_rows, h.code, date.today(), slot, intraday=False)  # 장중 판정은 실시간 알림으로만
            if t:
                z, sp_core, src, score = t["z_score"] or 0.0, team_anomaly.speech(t, h.name, mode, date.today()), "team", team_anomaly.score(t)
                key = f"anomaly:{h.code}:{t['trade_date']}"
            elif session_open:  # 장중 자체 판정은 하지 않는다 (12-08 결정: 종목당 월 2.3회, 시장 급변일에 몰림)
                continue
            else:
                a = await market.local_anomaly(h.code, h.change_rate, hist)
                if not a.is_anomaly:
                    continue
                key = f"anomaly:{h.code}:{move_day}"
                z, src, score = a.z, "local", 50 + abs(a.z) * 5
                sp_core = anomaly_speech(mode, h.name, h.change_rate, a, imp.delta, key in alerted, day)
            anomaly_codes.add(h.code)
            # 왜 움직였나: 움직임 전에 나온 공시 > 뉴스 > 시장 흐름 (확인된 근거 하나만, 단정하지 않음)
            c = cause.explain(h.change_rate, z, [d for d in discs if d.code == h.code],
                              [n for n in news if n.code == h.code],
                              await market.index_for(h.code), market_removed=bool(t) or (src == "local" and a.adjusted))
            sp = sp_core
            if mode != "investor" or c.kind in ("disclosure", "disclosure_untimed", "disclosure_weak", "news"):
                sp = _end(sp) + " " + c.text
            item = BriefingItem(
                key=key, kind="anomaly",
                title=f"{h.name} {'급등' if h.change_rate > 0 else '급락'}" + (" · 자체 판정" if src == "local" else ""),
                score=score, speech=sp,
                data={"code": h.code, "change_rate": h.change_rate, "z": round(z, 2), "delta": imp.delta,
                      "cause": c.kind, "source": src, **({"signal": {k: str(v) if isinstance(v, date) else v
                                                                    for k, v in t.items()}} if t else {})},
            )
            items.append(item)
            if c.kind.startswith("disclosure") and c.item:
                cause_disc[h.code + c.item.title] = item

    # 자산 영향도 상위 3종목
    if "impact" in kinds:
        for imp in [i for i in impacts if i.holding.code not in anomaly_codes][:3]:
            h = imp.holding
            items.append(BriefingItem(
                key=f"impact:{h.code}:{today}:{slot}", kind="impact", title=f"{h.name} {move(h.change_rate, False)}",
                score=30 + imp.share_of_move * 20,
                speech=impact_speech(mode, h.name, h.change_rate, imp.delta, imp.weight, day),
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
        name = names.get(it.code, it.code)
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
                                      data={"code": it.code, "title": it.title, "url": it.url, "importance": sc}))

    # 해외 증시
    sp = overseas_speech(mode, indices, slot, clock.now_kst()) if "overseas" in kinds and indices else ""
    if sp:  # 해외 지수 데이터가 없으면(프리마켓에 다우만 있던 경우 포함) 항목을 만들지 않는다
        items.append(BriefingItem(key=f"overseas:{today}:{slot}", kind="overseas", title="미국 증시", score=90,
                                  speech=sp, data={"indices": [i.model_dump() for i in indices]}))

    # 국내 주요 지표 (팀 DB에 값이 있을 때만, 아침에): 기준금리·실업률·성장률 + 원·달러 환율·국고채 3년·10년
    if "macro" in kinds and (macro_rows or rates):
        sp = macro_speech(mode, macro_rows) if macro_rows else ""
        if rates:
            head = "환율과 국고채 금리도 볼게요. " if mode == "easy" else ""
            sp = (sp + " " if sp else "") + head + market_rates_speech(rates) + "."
        items.append(BriefingItem(key=f"macro:{today}", kind="macro", title="국내 주요 지표", score=40, speech=sp,
                                  data={"items": [{**r, "period_end": str(r["period_end"])} for r in macro_rows],
                                        "rates": [{"label": n, "unit": u, "value": q.value, "as_of": q.as_of}
                                                  for n, u, q in rates]}))

    # 관심 종목
    if "watch" in kinds:
        for q in watch_quotes:
            if q:
                items.append(BriefingItem(key=f"watch:{q.code}:{today}", kind="watch", title=f"관심 {q.name}", score=8,
                                          speech=f"관심 종목 {josa(q.name, '은는')} {day} {move(q.change_rate)}.",
                                          data=q.model_dump()))

    # 주간 변동 (주말)
    if "weekly" in kinds and holdings:
        series = await asyncio.gather(*(market.dated_closes(h.code) for h in holdings))
        weekly, skipped = [], []
        for h, ser in zip(holdings, series):
            r = week_change(ser, date.today())
            if r is None:
                skipped.append(h.name)
                continue
            # 원화 금액은 지금 평가액에 주가 변화율을 적용한 값 (미국 종목의 환율 변화는 넣지 않는다)
            weekly.append((h, r, h.value - h.value / (1 + r / 100)))
        if weekly:
            wk_delta = sum(w[2] for w in weekly)
            best = max(weekly, key=lambda w: w[1])
            worst = min(weekly, key=lambda w: w[1])
            sp = f"이번 주 자산은 {gain(wk_delta)}."
            if len(weekly) > 1:
                sp += (f" 가장 강했던 종목은 {josa_ro(best[0].name)}, {move(best[1])}. "
                       f"가장 약했던 종목은 {josa_ro(worst[0].name)}, {move(worst[1])}.")
            if skipped:
                label = ", ".join(skipped[:2]) + (" 등" if len(skipped) > 2 else "")
                sp += f" {josa(label, '은는')} 이번 주 시세를 받지 못해 빼고 계산했어요."
            items.append(BriefingItem(
                key=f"weekly:{today}", kind="weekly", title="이번 주 자산 변화", score=95, speech=sp,
                data={"weekly_delta": wk_delta, "rates": {w[0].code: round(w[1], 2) for w in weekly},
                      "skipped": [h.code for h in holdings if h.name in skipped]},
            ))

    # 일정: 국내(팀 AIR DB, 내 종목 업종의 과거 반응 포함) 먼저, 7일 안의 것만
    if "schedule" in kinds:
        from .analysis.event_impact import event_speech
        week = [e for e in kr_sched if (e["date"] - date.today()).days <= 7]
        # 중요한 일정부터, 같으면 날짜 순. 반응 근거는 말하는 내용에만 쓴다.
        #   거시 일정: 달력 중요도(★3 30 > ★2 20 > ★1 10)
        #   내 종목 공시 일정(유상증자·주총·IR): 그 공시의 별점 × (1 + 보유 비중) (importance.issuer_schedule_score)
        mine = sorted({c for e in week for c in e.get("targets") or []})
        table = await market.disclosure_table(mine) if mine else None
        scores = {e["case_key"]: _schedule_score(e, table, weights) for e in week}
        week = sorted(week, key=lambda e: (-scores[e["case_key"]], e["date"]))
        for i, ev in enumerate(week[:2]):
            items.append(BriefingItem(key=f"krsched:{ev['case_key']}", kind="schedule", title=ev["title"],
                                      score=scores[ev["case_key"]] - i,
                                      speech=event_speech(ev, names, mode, codes=codes),
                                      # mine: 보유 종목이 드러나는 일정 → 외부 음성 합성 금지 (backend 공개 문장 규칙)
                                      data={**ev, "date": ev["date"].isoformat(), "mine": bool(ev.get("targets"))}))
        for i, ev in enumerate(sched[:2]):
            items.append(BriefingItem(key=f"schedule:{ev.date}:{ev.title}", kind="schedule", title=ev.title,
                                      # 연준 금리 결정은 국내 증시에도 크게 영향을 주는 일정이라 항목 수 제한에 밀리지 않게
                                      score=(28 if "연준" in ev.title else 5) - i,
                                      speech=f"{_when(ev.date)} {ev.title} 일정이 있어요.",
                                      data=ev.model_dump()))

    items.sort(key=lambda x: x.score, reverse=True)
    items = items[:MAX_ITEMS]
    for i in items:
        i.speech = _end(i.speech)
    script = " ".join([GREETING[slot], *(i.speech for i in items), "궁금한 점이 있으면 바로 물어보세요."])

    if mark:
        storage.mark_delivered(user_id, [i.key for i in items if i.kind in ("news", "disclosure", "anomaly")] + merged_keys)

    return BriefingResponse(slot=slot, generated_at=datetime.now(KST), mode=mode, items=items,
                            script=script)


def impacts_by_code(impacts, codes):
    """impacts(영향도순)를 codes 순서로 재정렬 — histories와 짝을 맞추기 위해."""
    by = {i.holding.code: i for i in impacts}
    return [by[c] for c in codes]


def merge_disclosures(alerts: list[BriefingItem], disc_items: dict, mode: Mode) -> list[BriefingItem]:
    """같은 종목의 이상 변동과 중요 공시는 알림 하나로 (12-08 사용자 결정: 하루 알림 칸 아끼기).
    공시가 움직임보다 먼저 나왔으면 원인 문장("… 공시 영향으로 보여요"), 아니면 "공시도 나왔어요" 로 붙인다.
    합친 공시 키는 data.merged_keys 에 남겨 알림을 보낼 때 같이 '전달' 표시한다."""
    anoms = {a.data["code"]: a for a in alerts if a.kind == "anomaly"}
    out = []
    for a in alerts:
        host = anoms.get(a.data.get("code")) if a.kind == "disclosure" else None
        if host is None:
            out.append(a)
            continue
        d = disc_items[a.key]
        c = cause.explain(host.data["change_rate"], host.data.get("z") or 0.0, [d], [], None, market_removed=True)
        extra = c.text if c.kind in ("disclosure", "disclosure_untimed") \
            else f"{host.data['name']}에서 {disclosure_title(d.title)} 공시도 나왔어요"
        host.speech = _end(host.speech) + " " + _end(extra)
        host.score = max(host.score, a.score)
        host.data.setdefault("merged_keys", []).append(a.key)
        host.data.setdefault("disclosures", []).append({"title": d.title, "url": d.url, "cause": c.kind})
        host.data.setdefault("disclosure_labels", []).append(cause._label(d))
    return out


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
    histories, discs, team_rows = await asyncio.gather(
        asyncio.gather(*(market.history(c) for c in codes)), market.timed_disclosures(codes),
        market.anomaly_signals(codes, days=1),
    )
    alerts: list[BriefingItem] = []
    session_open = team_anomaly.kr_session_open(clock.now_kst())
    move_day, day = clock.move_day(clock.now_kst()).isoformat(), clock.move_word()
    for imp, hist in zip(impacts_by_code(impacts, codes), histories):
        h = imp.holding
        t = team_anomaly.pick(team_rows, h.code, date.today())
        if t:  # 데이터팀 판정(흐름 5·6)이 정본
            alerts.append(BriefingItem(
                key=f"anomaly:{h.code}:{t['trade_date']}", kind="anomaly",
                title=f"{h.name} 평소보다 큰 움직임", score=team_anomaly.score(t),
                speech=team_anomaly.speech(t, h.name, mode, date.today()),
                data={"code": h.code, "name": h.name, "change_rate": h.change_rate, "z": t["z_score"],
                      "source": "team", "scope": t["signal_scope"], "bar_time": t.get("bar_time")},
            ))
            continue
        if session_open:  # 장중엔 데이터팀 장중 판정만 (자체 판정은 장 마감 뒤 종가로만)
            continue
        a = await market.local_anomaly(h.code, h.change_rate, hist)
        if a.is_anomaly:
            alerts.append(BriefingItem(
                key=f"anomaly:{h.code}:{move_day}", kind="anomaly",
                title=f"{h.name} {h.change_rate:+.1f}% 평소보다 큰 움직임 · 자체 판정", score=50 + abs(a.z) * 5,
                speech=anomaly_speech(mode, h.name, h.change_rate, a, imp.delta, False, day),
                data={"code": h.code, "name": h.name, "change_rate": h.change_rate, "z": round(a.z, 2),
                      "source": "local", "market_adjusted": a.adjusted},
            ))
    names = {h.code: h.name for h in holdings}
    disc_items: dict[str, object] = {}
    for d in discs:
        sc = importance.score(d, weights.get(d.code, 0.0))
        if importance.base_score(d) >= 0.7:
            name = names.get(d.code, d.code)
            key = f"disclosure:{d.code}:{d.title}"
            disc_items[key] = d
            alerts.append(BriefingItem(key=key, kind="disclosure",
                                       title=f"[공시] {name} {_clean_title(d.title)}", score=20 + sc * 30,
                                       speech=disclosure_speech(mode, name, d.title),
                                       data={"code": d.code, "title": d.title, "url": d.url}))
    seen = storage.already_delivered(user_id, [a.key for a in alerts])
    alerts = [a for a in alerts if a.key not in seen]
    alerts = merge_disclosures(alerts, disc_items, mode)
    alerts.sort(key=lambda x: x.score, reverse=True)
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
        storage.mark_delivered(user_id, [k for a in alerts for k in (a.key, *a.data.get("merged_keys", []))])
    else:
        alerts = alerts[:max(0, s.alerts_daily_max - storage.pushes_today(user_id))]
    return alerts
