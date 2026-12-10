"""양방향 음성 대화.

iOS 앱이 음성 인식(STT)으로 받은 문장을 보내면, 필요한 데이터를 조회해 짧은 답변을 돌려준다.
1) 규칙으로 질문 종류를 고른다 (rules.py)
2) 규칙이 모르면 Claude에 종류만 물어본다 (clients/claude.py. 키가 있을 때, 가린 문장만 보냄)
3) 답변 문장은 항상 서버가 만든다 (answer). 잔고와 답변은 Claude로 나가지 않는다
음성 주문·자동매매는 기획상 제외 범위라 요청이 와도 실행하지 않는다.
"""
import asyncio
import re
import uuid

from . import clock, storage
from .analysis import cause, importance, team_anomaly
from .analysis.impact import portfolio_impacts, total_profit_rate
from .briefing import anomaly_items, build_briefing, find_anomalies, load_context
from .clients import claude
from .config import settings
from .rules import CALL_NAME, FOLLOW_UP, MINE, US_WORD, WHY, compact, rule_intent
from .schemas import ChatRequest, ChatResponse, Holding, Mode, UserSettings
from .services.market import US_STOCKS, is_us, market
from .speech import (clean_title, disclosure_speech, domestic_speech, end_sentence, josa, josa_ro, krw, krw_approx, macro_speech, market_rates_speech, move,
                     news_speech, overseas_speech, pct, price_text, public, schedule_speech, summary_speech)

# 자산 질문에서 무엇을 묻는지
WORST = re.compile(r"내린|떨어진|떨어졌|빠진|걱정|최악|하락")
LIST = re.compile(r"뭐있|뭐가있|목록|어떤종목|무슨종목|종목뭐|종목알려|몇개")

TOOL = {"news": "get_news", "disclosure": "get_disclosures", "price": "get_quote", "index": "get_overseas_market",
        "kr_index": "get_domestic_market",
        "schedule": "get_schedule", "portfolio": "get_portfolio",
        "metric": "get_stock_stats", "anomaly": "get_anomalies", "macro": "get_macro", "briefing": "get_briefing"}
STOCK_INTENTS = ("news", "disclosure", "price", "metric")  # 어떤 종목인지 알아야 답하는 종류
MAX_STOCKS = 3  # 한 번에 읽어 줄 종목 수
CALL_REPLY = public("네, 말씀하세요.")
GREET_REPLY = public("안녕하세요, 키바예요. 종목 시세나 뉴스, 시장 상황, 내 자산을 물어보세요.")
END_REPLY = public("네, 브리핑을 마칠게요. 좋은 하루 보내세요.")
ORDER_REPLY = public("음성 주문은 아직 지원하지 않아요. 주문은 영웅문 앱에서 직접 해 주세요. 시세나 뉴스는 바로 알려드릴 수 있어요.")
ADVICE_REPLY = public("사고파는 판단이나 주가 예측은 도와드리지 않아요. 시세나 뉴스, 공시는 알려드릴 수 있어요.")
US_DISCLOSURE_REPLY = "미국 종목 공시는 아직 연결되어 있지 않아요."
FIXED_REPLY = {"advice": ADVICE_REPLY, "order": ORDER_REPLY, "end": END_REPLY, "greet": GREET_REPLY}  # 조회 없이 바로 답하는 종류
NO_HOLDINGS_REPLY = "보유 종목을 확인하지 못했어요. 잔고가 비어 있거나 조회가 잠시 안 되고 있어요."
UNKNOWN_REPLY = public("죄송해요, 그건 제가 답해드릴 수 없어요. 국내와 미국 종목, 코스피, 미국 증시, 내 수익률은 알려드릴 수 있어요.")

_last_code: dict[str, str] = {}  # 세션별 마지막 종목 ("그럼 뉴스는?"에 쓰임. 메모리, 운영 시 Redis 등으로)


# ---------- 답변 만들기 (외부 AI를 거치지 않음) ----------
def _profit(h: Holding) -> str:
    return f"{pct(h.profit_rate)} {'수익' if h.profit_rate >= 0 else '손실'}이에요."


# 내 자산 질문
async def portfolio_reply(mode: Mode, focus: str = "summary", code: str | None = None) -> str:
    hs = await market.holdings()
    if not hs:
        return NO_HOLDINGS_REPLY
    if code:
        h = next((h for h in hs if h.code == code), None)
        if not h:
            return "그 종목은 보유 종목에 없어요."
        return (f"{josa(h.name, '은는')} {h.qty}주 갖고 계시고, 평균 {krw(h.avg_price)}에 사셨어요. "
                f"평가금액은 {krw_approx(h.value)}이고 "
                f"수익률은 {_profit(h)}")
    if focus == "list":
        top = sorted(hs, key=lambda h: h.value, reverse=True)[:5]
        return f"보유 종목은 {len(hs)}개예요. 금액이 큰 순서로 {josa(', '.join(h.name for h in top) + (' 등' if len(hs) > 5 else ''))} 있어요."
    if focus == "worst":
        w = min(hs, key=lambda h: h.change_rate)
        if w.change_rate > -0.05:  # move()가 보합으로 읽는 값은 '내렸다'고 하지 않는다
            return "오늘 내린 보유 종목은 없어요."
        return f"보유 종목 중 오늘 가장 많이 내린 건 {josa_ro(w.name)}, {move(w.change_rate)}."
    _, total, day = portfolio_impacts(hs)
    msg = summary_speech(mode, total, day, total_profit_rate(hs), "")
    best = max(hs, key=lambda h: h.change_rate)
    if best.change_rate >= 0.05:
        return msg + f" 가장 많이 오른 종목은 {josa_ro(best.name)}, {move(best.change_rate)}."
    return msg + " 오늘 오른 종목은 없어요."


# "내 종목 뉴스 있어?": 보유 종목 전체에서 중요한 2건
async def my_articles_reply(intent: str, mode: Mode) -> str:
    hs = await market.holdings()
    if not hs:
        return NO_HOLDINGS_REPLY
    names = {h.code: h.name for h in hs}
    weights = {i.holding.code: i.weight for i in portfolio_impacts(hs)[0]}
    found = await (market.news_for(list(names.items())) if intent == "news" else market.disclosures(list(names)))
    top = sorted(found, key=lambda n: importance.score(n, weights.get(n.code, 0.0)), reverse=True)[:2]
    say = news_speech if intent == "news" else disclosure_speech
    return (" ".join(say(mode, names.get(n.code, n.code), n.title) for n in top)
            or f"보유 종목에 새로 나온 {'소식은' if intent == 'news' else '공시는'} 없어요.")


# "왜 올랐어?": 실제 등락을 먼저 말하고, 이유는 브리핑·알림과 같은 cause.explain 으로 고른다 (12-10).
# 움직임 전에 나온 공시(측정상 크게 움직이는 유형만) > 움직임 창 안의 관련 보도 > 시장 흐름. 원인이라고 단정하지 않는다
NO_REASON = "이유를 다룬 공시나 기사는 아직 찾지 못했어요."


async def why_reply(code: str) -> str:
    q = await market.quote(code)
    if not q:
        return "시세를 가져오지 못했어요."
    day = "오늘" if is_us(code) else clock.move_word()
    msg = f"{josa(q.name, '은는')} {day} {move(q.change_rate)}."
    if abs(q.change_rate) < 0.05:
        return msg
    # 이상 변동 여부는 브리핑·알림과 같은 판정 (find_anomalies). 아니면 z 0 으로 두어 '크게 움직였다' 고 말하지 않는다
    found, discs, news, index, groups = await asyncio.gather(
        find_anomalies([(code, q.change_rate)]),
        market.timed_disclosures([code]) if not is_us(code) else asyncio.sleep(0, []),
        market.cause_news([(code, q.name)]), market.index_for(code), market.group_indices(code))
    a = found.get(code)
    if isinstance(a, dict):  # 데이터팀 판정: 시장 영향을 이미 뺐다
        z, removed = a.get("z_score") or 0.0, True
    elif a is not None:  # 자체 판정
        z, removed = a.z, a.adjusted
    else:
        z, removed = 0.0, False
    why = cause.explain(q.change_rate, z, [d for d in discs if d.code == code], [n for n in news if n.code == code],
                        index, market_removed=removed, groups=groups)
    if a is None and why.kind in ("normal", "unknown"):
        return f"{msg} {NO_REASON}"  # 판정이 없는 장중 등에는 '평소 범위' 라고 단정하지 않는다
    return f"{msg} {end_sentence(why.text)}"


# (물어본 말, 수치 이름, 읽는 이름, 값을 읽는 방법). 여기 없는 수치는 모른다고 답한다
METRICS = [
    (r"per|피이알", "per", "PER은", lambda v: f"{v:g}배예요."),
    (r"pbr|피비알", "pbr", "PBR은", lambda v: f"{v:g}배예요."),
    (r"eps", "eps", "주당순이익은", lambda v: f"{'마이너스 ' if v < 0 else ''}{krw(v)}이에요."),
    (r"roe", "roe", "ROE는", lambda v: f"{'마이너스 ' if v < 0 else ''}{abs(v):g}%예요."),
    (r"시가총액|시총", "cap", "시가총액은", lambda v: f"{krw_approx(v)}이에요."),
    (r"최고가|신고가|52주(?!.*(?:최저|신저))", "high", "최근 250거래일 최고가는", lambda v: f"{krw(v)}이에요."),
    (r"최저가|신저가", "low", "최근 250거래일 최저가는", lambda v: f"{krw(v)}이에요."),
]
NO_METRIC = re.compile(r"역대|사상|상장이후|오늘.*(?:최고|최저)|배당|거래량|거래대금|매출|이익|부채")


# PER, 시가총액, 최고가 같은 수치
async def metric_reply(message: str, code: str) -> str:
    t = compact(message)
    asked = [] if NO_METRIC.search(t) else [m for m in METRICS if re.search(m[0], t)]
    if not asked:
        return "그 수치는 아직 알려드리지 못해요. PER이나 시가총액, 최근 최고가는 알려드릴 수 있어요."
    if is_us(code):
        return "미국 종목은 현재가와 뉴스만 알려드릴 수 있어요."
    q, stats = await market.quote(code), await market.stats(code)
    return f"{q.name if q else code} " + " ".join(
        f"{label} {say(stats[key]) if key in stats else '확인되지 않았어요.'}" for _, key, label, say in asked)


# 평소보다 크게 움직였는지. 종목을 말하지 않으면 보유 종목 전체를 본다
async def anomaly_reply(mode: Mode, code: str | None) -> str:
    if code:
        q, hist = await market.quote(code), await market.history(code)
        if not q or len(hist) < 6:
            return "평소 움직임을 확인하지 못했어요."
        a = (await find_anomalies([(code, q.change_rate)])).get(code)  # 브리핑·알림과 같은 판정
        if isinstance(a, dict):  # 데이터팀 판정
            return team_anomaly.speech(a, q.name, mode, clock.now_kst().date())
        size = "평소와 비교해 이상 변동은 아니에요."
        if a:
            size = f"{'시장 움직임을 빼고 봐도 ' if a.adjusted else ''}평소 하루 변동폭의 약 {abs(a.z):.1f}배로 크게 움직였어요."
        day = "오늘" if is_us(code) else clock.move_word()
        return f"{josa(q.name, '은는')} {day} {move(q.change_rate)}. {size}"
    c = await load_context(UserSettings(mode=mode), set(), "", True)
    if not c.impacts:
        return NO_HOLDINGS_REPLY
    found = sorted(await anomaly_items(c), key=lambda i: i.score, reverse=True)
    msg = " ".join(i.speech for i in found[:3]) or "보유 종목 중에 평소보다 크게 움직인 종목은 없어요."
    unknown = sum([len(await market.history(i.holding.code)) < 6 for i in c.impacts])
    return msg + (f" {unknown}개 종목은 확인하지 못했어요." if unknown else "")


# 종목 하나의 공시·뉴스·시세
async def stock_reply(intent: str, code: str, mode: Mode) -> str:
    if intent == "disclosure" and is_us(code):
        return US_DISCLOSURE_REPLY
    q = await market.quote(code)
    name = q.name if q else code
    if intent == "disclosure":
        d = await market.disclosures([code])
        return f"{name} 최근 공시는 {clean_title(d[0].title)}입니다." if d else f"{name}의 최근 공시는 없어요."
    if intent == "news":
        n = await market.news(code, name)
        # 최신순이라 중요도가 같으면 새 기사가 뽑힌다
        return news_speech(mode, name, max(n, key=importance.base_score).title) if n else f"{name} 관련 새 소식은 아직 없어요."
    if not q:
        return "시세를 가져오지 못했어요."
    msg = f"{josa(q.name, '은는')} 지금 {price_text(q.price, q.currency)}, 오늘 {move(q.change_rate)}."
    h = next((h for h in await market.holdings() if h.code == code), None)
    if h:
        msg += f" 보유하신 {h.qty}주 기준 수익률은 {_profit(h)}"
    return msg


# 다음 금리 결정일 (한국은행·연준 중 물어본 쪽, 안 밝히면 둘 다)
async def rate_decision_reply(message: str) -> str:
    """금리 결정은 6~7주마다 있어서 일주일이 아니라 60일 안에서 찾는다."""
    t = compact(message)
    korea, us = bool(re.search(r"한국|한은|금통위|국내|우리나라", t)), bool(re.search(r"미국|연준|fomc", t))
    names = [n for n, asked in (("한국은행", korea), ("연준", us)) if asked or korea == us]
    ev = await market.schedule(60)
    found = [next((e for e in ev if n in e.title and "금리" in e.title), None) for n in names]
    return public(" ".join(schedule_speech(e) if e else f"{n} 금리 결정일은 확인하지 못했어요." for n, e in zip(names, found)))


# 질문 종류에 맞는 데이터를 조회해 문장으로
async def answer(intent: str | None, message: str, code: str | None, mode: Mode, user_id: str) -> str:
    if intent in FIXED_REPLY:
        return FIXED_REPLY[intent]
    if intent == "anomaly":
        return await anomaly_reply(mode, code)
    if intent == "portfolio":
        t = compact(message)
        focus = "worst" if WORST.search(t) else "list" if LIST.search(t) else "summary"
        msg = await portfolio_reply(mode, focus, code)
        return msg + " 종목 이름을 말씀하시면 자세히 알려드릴게요." if mode == "easy" and not code else msg
    if intent == "briefing":
        return (await build_briefing(user_id)).script
    if intent == "macro":
        rows, rates = await asyncio.gather(market.macro(), market.market_rates())
        if not rows and not rates:
            return "금리 같은 경제 지표를 가져오지 못했어요."
        parts = [macro_speech(rows)] if rows else []
        if rates:
            parts.append(public(market_rates_speech(rates) + "."))
        return " ".join(parts)
    if intent == "kr_index":
        idx = await market.domestic()
        return domestic_speech(idx) if idx else "코스피와 코스닥 지수를 가져오지 못했어요."
    if intent == "index":
        idx = await market.overseas()
        return overseas_speech(mode, idx) if idx else "미국 증시 데이터는 아직 연결되어 있지 않아요."
    if intent == "schedule":
        if code:
            return "종목별 실적 발표 일정은 아직 연결되어 있지 않아요. 종목 뉴스나 공시는 알려드릴 수 있어요."
        if re.search(r"금리|금통위|fomc", compact(message)):
            return await rate_decision_reply(message)
        ev = await market.schedule(codes=[h.code for h in await market.holdings()])
        return public(" ".join(schedule_speech(e) for e in ev[:2]) or "앞으로 일주일 안에 확인된 경제 일정이 없어요.")
    if intent not in STOCK_INTENTS:
        return UNKNOWN_REPLY
    if code and intent == "metric":
        return await metric_reply(message, code)
    if code and intent == "news" and WHY.search(compact(message)):
        return await why_reply(code)
    if code:
        return await stock_reply(intent, code, mode)
    if intent in ("news", "disclosure") and MINE.search(compact(message)):
        return await my_articles_reply(intent, mode)
    return "어떤 종목이 궁금하세요? 종목 이름을 같이 말씀해 주세요."


# 대화 한 턴 처리
async def handle_chat(req: ChatRequest) -> ChatResponse:
    session_id = req.session_id or uuid.uuid4().hex
    text = CALL_NAME.sub("", req.message).strip()
    if not text:  # "키바야"라고 부르기만 한 경우
        return ChatResponse(session_id=session_id, reply=CALL_REPLY, end_conversation=False, tools_used=[])

    code = market.resolve_code(text)
    intent = rule_intent(text, code)
    if intent is None and settings.llm_enabled:
        intent = await claude.classify(text, [*market.names(), *US_STOCKS], settings.anthropic_api_key, settings.llm_model)
        if intent == "index" and not US_WORD.search(compact(text)):
            intent = None
    if intent is None and code:
        intent = "price"  # 종목 이름만 말한 경우

    if code:
        _last_code[session_id] = code
    elif intent in STOCK_INTENTS and not MINE.search(compact(text)):
        if FOLLOW_UP.match(compact(text)):
            code = _last_code.get(session_id)
        else:
            intent = None  # 모르는 대상("축구 소식")에 앞 종목으로 답하지 않는다
    if intent == "end":
        _last_code.pop(session_id, None)
    user = await asyncio.to_thread(storage.or_default, UserSettings(), storage.get_settings, req.user_id)
    codes = market.resolve_codes(text) if intent in (*STOCK_INTENTS, "portfolio", "anomaly") else []
    if len(codes) > 1:
        reply = " ".join([await answer(intent, text, c, user.mode, req.user_id) for c in codes[:MAX_STOCKS]])
        if len(codes) > MAX_STOCKS:
            reply += " 한 번에 세 종목까지 알려드려요."
    else:
        reply = await answer(intent, text, code, user.mode, req.user_id)
    return ChatResponse(session_id=session_id, reply=reply, end_conversation=intent == "end",
                        tools_used=[TOOL[intent]] if intent in TOOL else [])
