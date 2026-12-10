"""양방향 음성 대화.

iOS 앱이 음성 인식(STT)으로 받은 문장을 보내면, 필요한 데이터를 조회해 짧은 답변을 돌려준다.
- LLM 키가 있으면: Claude가 도구(tool)를 골라 조회하고 답변 생성
- 없으면: 키워드 규칙으로 동작 (시연·오프라인용)
음성 주문·자동매매는 기획상 제외 범위라 요청이 와도 실행하지 않는다.
"""
import asyncio
import json
import re
import uuid
from .speech import tone
from collections import defaultdict

from .plain import plain_disclosure, spoken_disclosure
from .view import build_view
from . import order_intent, storage
from .analysis import flow
from .briefing import _when, build_briefing, ieyo, josa, josa_ro, macro_speech
from .config import settings
from .schemas import ChatRequest, ChatResponse, Mode
from .services.market import is_us as market_is_us, market
from .speech import gain, headline, krw, krw_approx, krw_round, market_rates_speech, move, pct, price_text, signed_krw
from .stt_fix import fix_transcript, strip_wake
from . import budget
from .insight import move_reason, upcoming
from .analysis.event_impact import base_rate_speech

END_WORDS = ["그만", "종료", "끝내", "끝낼", "됐어", "고마워", "고맙", "수고", "잘자", "바이바이"]  # "바이"는 "바이오"와 겹쳐서 제외
QTY_RE = re.compile(r"몇\s?주|몇\s?개|수량|보유량|얼마나\s?(갖|가지|들고|샀)|주\s?(갖고|가지고|들고)\s?있|(갖고|가지고|들고)\s?있는|[가-힣](?<!거래)(?<!물)(?<!판매)(?<!생산)량(\s|$|[?.!])|(^|\s)양(\s|$|[?.!])")
# 수익률 '분석' 질문: 종목별 수익률, 비중, 제일 손해·이익 본 종목 (띄어쓰기 뺀 문장에서 찾음)
PF_RE = re.compile(r"(손해|손실)\s?(보는|본|난|중|인)?\s?(종목|주식|거)|손해\s?(보는|본|난|중)|손실\s?(난|중|인|보는)|마이너스인|종목별|각각|하나씩|비중|쏠|분석|(제일|가장|젤|어떤|어느|뭐가|최고|최악|많이).{0,8}(손해|손실|잃|이익|수익|벌|나쁜|좋은|잘된|못된|오른|떨어진|내린|빠진|많이가진|많이산|많이들고|크게)|(손해|손실|이익|수익).{0,4}(제일|가장|큰|많은)|많이(가진|갖고|가지고|들고)")


def _pnl(h) -> float:
    return h.value - h.value / (1 + h.profit_rate / 100) if h.profit_rate > -100 else 0.0


def portfolio_detail(t: str, hs: list, mode: Mode) -> str:
    """종목별 수익률·손익, 비중, 제일 손해·이익 본 종목. 사실만 말하고 사라·팔라는 말은 하지 않음."""
    total = sum(h.value for h in hs) or 1.0
    by_w = sorted(hs, key=lambda h: h.value, reverse=True)
    by_pr = sorted(hs, key=lambda h: h.profit_rate)
    def one(h) -> str:
        pr = h.profit_rate
        if mode == "easy":  # 쉽게: 퍼센트 대신 내 돈으로 얼마
            return f"{josa(h.name, '은는')} 처음 샀을 때보다 {gain(_pnl(h))}"
        if mode == "investor":
            return f"{h.name} {pct(pr)} {'수익' if pr >= 0 else '손실'}, 손익 {signed_krw(_pnl(h))}, 비중 {h.value / total * 100:.0f}%"
        return f"{h.name} {pct(pr)} {'수익' if pr >= 0 else '손실'}, {gain(_pnl(h))}"
    if re.search(r"비중|쏠|많이(가진|갖고|가지고|산|들고)", t):
        top = by_w[:3]
        msg = "비중은 " + ", ".join(f"{h.name} {h.value / total * 100:.0f}퍼센트" for h in top) + "예요."
        if by_w[0].value / total >= 0.5:
            msg += f" {josa(by_w[0].name, '이가')} 전체의 절반이 넘어요."
        return msg
    daily = re.search(r"오늘|어제보다|지금", t) or (re.search(r"오른|내린|떨어진", t) and not re.search(r"수익|손해|손실|이익|벌|잃|산가격|처음", t))
    if daily and re.search(r"제일|가장|젤|많이|어떤|어느|뭐가", t) and re.search(r"오른|내린|떨어진|올랐|내렸|빠진", t):
        down = bool(re.search(r"내린|떨어진|내렸|빠진", t))
        h = sorted(hs, key=lambda x: x.change_rate)[0 if down else -1]
        if (h.change_rate >= 0) == down and h.change_rate != 0:
            return f"오늘 {'내린' if down else '오른'} 종목은 없어요. " + (f"{josa(h.name, '이가')} {move(h.change_rate)}.")
        word = "가장 많이 떨어진" if down else "가장 많이 오른"
        if mode == "easy":
            return f"오늘 {word} 건 {ieyo(h.name)}. {move(h.change_rate)}."
        return f"오늘 {word} 종목은 {josa_ro(h.name)}, {move(h.change_rate)}."
    if re.search(r"손해|손실|잃|나쁜|못된|떨어진|최악", t) and not re.search(r"종목별|각각|하나씩|분석", t):
        w = by_pr[0]
        if w.profit_rate >= 0:
            return "지금 손실인 종목은 없어요. " + f"수익률이 제일 낮은 건 {one(w)}이에요."
        if re.search(r"있어|있나|있니|뭐야|어떤|어느|알려", t) and not re.search(r"제일|가장|젤|최악", t):  # "손해 보는 종목 있어?": 손실인 종목을 모두(셋까지)
            losers = [h for h in by_pr if h.profit_rate < 0]
            return f"손실인 종목은 {len(losers)}개예요. " + ". ".join(one(h) for h in losers[:3]) + "."
        if mode == "easy":
            return f"처음 샀을 때보다 가장 많이 줄어든 건 {ieyo(w.name)}. {gain(_pnl(w))}."
        return f"산 가격 대비 수익률이 가장 낮은 종목은 {josa_ro(w.name)}, 마이너스 {pct(abs(w.profit_rate))}예요. 평가 손익은 마이너스 {krw_approx(abs(_pnl(w)))}이에요."
    if re.search(r"이익|수익|벌|좋은|잘된|오른|최고", t) and re.search(r"제일|가장|젤|어떤|어느|뭐가|최고|많이", t) and not re.search(r"종목별|각각|하나씩|분석", t):
        b = by_pr[-1]
        if b.profit_rate <= 0:
            return "지금 수익인 종목은 없어요. " + f"손실이 제일 적은 건 {one(b)}이에요."
        if mode == "easy":
            return f"처음 샀을 때보다 가장 많이 늘어난 건 {ieyo(b.name)}. {gain(_pnl(b))}."
        return f"산 가격 대비 가장 수익이 큰 종목은 {josa_ro(b.name)}, {pct(b.profit_rate)} 수익이에요. 금액으로는 {krw_approx(_pnl(b))} 늘었어요."
    rows = sorted(hs, key=lambda h: abs(_pnl(h)), reverse=True)[:5]
    cost = sum(h.value - _pnl(h) for h in hs)
    tot = (total / cost - 1) * 100 if cost else 0.0
    if mode == "easy":
        return "하나씩 알려 드릴게요. " + ". ".join(one(h) for h in rows) + f". 모두 합치면 처음 샀을 때보다 {gain(total - cost)}."
    return f"종목별로 알려드릴게요. " + ". ".join(one(h) for h in rows) + f". 전체로는 {pct(tot)} {'수익' if tot >= 0 else '손실'}이에요."


LIST_RE = re.compile(r"뭐\s?(갖고|가지고|들고)\s?있|보유\s?(종목|목록)|어떤\s?종목\s?(갖|가지|있)")
MAX_TURNS = 10

_ref: dict[str, str] = {}  # 세션별 마지막으로 말한 종목 이름 (이어 묻기용)
_FOMC_SPOKEN = re.compile(r"에프\s?오\s?엠\s?(씨|시)|f\s?o\s?m\s?c", re.I)
_FOLLOW = re.compile(r"(왜|이유|얼마|어때|올랐|내렸|떨어|빠졌|뉴스|공시|소식|몇\s?주|수익|손익)")
_MARKET_WORD = re.compile(r"(예수금|현금|잔액|잔고|주문\s?가능|출금\s?가능|지표|CPI|cpi|연준|fomc|FOMC|파월|금리|미국|시장|코스피|코스닥|지수|나스닥|환율|내\s?종목|내\s?(수익|주식|자산|계좌|돈)|전체|계좌|자산|업종|섹터|테마|산업|일정|종목은|종목\s?(있|뭐))")
_sessions: dict[str, list] = defaultdict(list)  # 세션별 대화 기록 (메모리. 운영 시 Redis 등으로)
_SESSIONS_MAX = 200  # 오래된 대화 세션부터 지움 (서버 메모리가 끝없이 늘지 않게, 대화 원문을 오래 들고 있지 않게)


def _prune_sessions() -> None:
    while len(_sessions) > _SESSIONS_MAX:
        _sessions.pop(next(iter(_sessions)))
    while len(_ref) > _SESSIONS_MAX:
        _ref.pop(next(iter(_ref)))

MODE_GUIDE = {
    "easy": "주식 용어에 익숙하지 않은 사람도 바로 이해하도록 전문 용어를 일상적인 말로 풀어서 설명한다. 듣는 사람을 낮추거나 가르치는 말투는 쓰지 않는다. 보합·순매수·시가총액 같은 말 대신 '거의 그대로', '산 게 더 많아요'처럼 쉬운 말로 한다.",
    "normal": "일반 투자자 눈높이로 핵심 숫자와 함께 설명한다.",
    "investor": "숙련 투자자에게 말하듯 군더더기 없이 숫자 위주로 말한다.",
}

SYSTEM_PROMPT = """너는 키움증권 영웅문 안의 음성 투자 비서 '키바'다. 키움의 '키'와 카피바라의 '바'에서 따온 이름이다.
사용자는 운동, 출근 준비, 이동 중이라 화면을 보지 않고 이어폰이나 애플워치로 듣는다.

규칙:
- 한국어로, 귀로 듣기 좋게 2~3문장 이내로 답한다. 목록·표·이모지·마크다운 금지.
- 숫자는 '21만 2천 원', '6.8% 올랐어요'처럼 읽기 쉽게 말한다. 퍼센트는 소수 첫째 자리까지, 지수는 소수점 없이 '5,296'처럼 말한다.
- 도구 결과에 suggested_speech가 있으면 그 문장을 우선 쓴다.
- 데이터는 반드시 도구로 조회해서 답한다. 모르는 건 추측하지 말고 모른다고 한다.
- 지금 질문에만 답한다. 앞선 답을 다시 언급하거나 고치거나 사과·변명하지 않는다.
- 특정 종목을 사라/팔라는 추천이나 주가 예측은 하지 않는다. 정보와 사실만 전달한다.
- "왜 올랐어/떨어졌어"는 get_move_reason으로 근거를 확인하고, 원인은 "~로 보여요"처럼 단정하지 않는다. 과거 공시 반응은 지나간 기록일 뿐 앞으로를 뜻하지 않는다고 덧붙인다.
- 경제 일정의 업종 반응은 status가 ready인 것만 숫자로 말하고, 지난 기록이지 이번 예측이 아니라고 덧붙인다.
- 매수·매도 주문, 자동매매는 지원하지 않는다. 요청 시 영웅문 앱에서 직접 해달라고 안내한다.
- 사용자가 대화를 끝내려 하면 end_conversation 도구를 호출하고 짧게 인사한다.
- 키바는 증권 비서다. 날씨, 맛집, 노래, 스포츠, 연예, 운세처럼 주식·경제와 상관없는 질문엔 도구를 쓰지 말고 "저는 증권 비서 키바라서 그런 정보는 잘 몰라요. 내 종목이나 시장 소식은 바로 알려 드릴게요."처럼 한두 문장으로 가볍게 넘긴다.
- 설명 방식: {mode_guide}
"""

TOOLS = [
    {"name": "get_portfolio", "description": "보유 종목, 수량, 평가금액, 수익률, 오늘 등락을 조회한다.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_quote", "description": "종목의 현재가와 등락률을 조회한다.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string", "description": "종목명 또는 6자리 코드"}},
                      "required": ["stock"]}},
    {"name": "get_news", "description": "종목 관련 최신 뉴스 제목을 조회한다.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string"}}, "required": ["stock"]}},
    {"name": "get_disclosures", "description": "종목의 최근 공시를 조회한다.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string"}}, "required": ["stock"]}},
    {"name": "get_move_reason", "description": "종목이 오늘 왜 움직였는지(공시·뉴스·시장 흐름 중 근거)와, 같은 종류의 과거 공시 뒤 3거래일 주가 반응을 조회한다.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string"}}, "required": ["stock"]}},
    {"name": "get_investor_flow", "description": "종목의 외국인·기관·개인 일자별 순매수 금액(백만원, 최신순)과 연속 순매수·순매도 일수를 조회한다. 사실만 말하고 앞으로의 주가는 말하지 않는다.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string"}}, "required": ["stock"]}},
    {"name": "get_overseas_market", "description": "미국 주요 지수 현황을 조회한다.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_market_glance", "description": "오늘 국내 시장 한눈에: 코스피·코스닥 오른/떨어진 종목 수, 오늘 강한 테마, 시장 전체 외국인·기관 순매수/순매도 1위 종목. '오늘 시장 어때', '뭐가 올랐어', '외국인 시장에서 뭐 샀어'에 쓴다.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_kr_market", "description": "코스피·코스닥 지수 현재값과 오늘 등락률, 원·달러·원·엔(100엔당)·원·유로 환율(전 영업일 기준), 국고채 3년·10년 금리를 조회한다.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_schedule", "description": "다가오는 국내(한국은행 금리 결정, 물가 발표 등)·미국 경제 일정과, 각 일정에 내 종목이 속한 업종이 과거 발표 다음 날 평소보다 몇 배 움직였는지(reaction, 표본 samples, 별점 stars, status가 ready일 때만 근거 충분), 현재 한국 기준금리(base_rate)와 가장 최근 미국 연준 금리 결정(us_rate)을 조회한다. stock을 주면 그 종목 기준.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string", "description": "선택. 종목명"}}}},
    {"name": "end_conversation", "description": "사용자가 대화를 끝내려 할 때 호출한다.",
     "input_schema": {"type": "object", "properties": {}}},
]


# ---------- 도구 실행 ----------

def _us_rate() -> dict | None:
    """LLM 도구용 미국 기준금리: 가장 최근 연준 결정 (결정일, 변경폭 %p, 목표 범위)."""
    from .clients.calendar import last_fomc
    r = last_fomc()
    return {"decided": r[0].isoformat(), "change_pp": r[1], "range": [r[2], r[3]], "note": "미국 연준 기준금리(목표 범위)"} if r else None

async def run_tool(name: str, args: dict) -> dict:
    if name == "get_portfolio":
        hs = await market.holdings(stale_ok=30)
        return {"holdings": [
            {"name": h.name, "qty": h.qty, "price": h.price, "change_rate_today": h.change_rate,
             "value": round(h.value), "profit_rate": round(h.profit_rate, 2)} for h in hs
        ], "total_value": round(sum(h.value for h in hs))}
    if name in ("get_quote", "get_news", "get_disclosures"):
        code = market.resolve_code(args.get("stock", ""))
        if not code:
            return {"error": f"'{args.get('stock')}' 종목을 찾지 못했어요."}
        q = await market.quote(code)
        if q and (not q.name or not q.price):  # 없어진 코드 등: 이름 없이 "는 지금 0원"이라고 말하지 않게
            return {"error": f"'{args.get('stock')}' 종목 시세를 찾지 못했어요."}
        if name == "get_quote":
            return q.model_dump() if q else {"error": "시세를 가져오지 못했어요."}
        if name == "get_news":
            items = await market.news(code, q.name if q else market.name_of(code))
            return {"stock": q.name if q else market.name_of(code), "news": [i.title for i in items[:3]]}
        items = await market.disclosures([code])
        return {"stock": q.name if q else market.name_of(code), "disclosures": [i.title for i in items[:3]]}
    if name == "get_move_reason":
        code = market.resolve_code(args.get("stock", ""))
        if not code:
            return {"error": f"'{args.get('stock')}' 종목을 찾지 못했어요."}
        return await move_reason(code)
    if name == "get_investor_flow":
        code = market.resolve_code(args.get("stock", ""))
        if not code:
            return {"error": f"'{args.get('stock')}' 종목을 찾지 못했어요."}
        rows = await market.investor_flow(code)
        return {"days": rows[:5], "unit": "백만원, 양수=순매수", "suggested_speech": flow.flow_speech(rows),
                "streak": {"외국인": flow.streak(rows, "frgn"), "기관": flow.streak(rows, "orgn")}}
    if name == "get_overseas_market":
        return {"indices": [i.model_dump() for i in await market.overseas()]}
    if name == "get_market_glance":
        from .analysis.glance import glance_speech
        g = await market.market_glance()
        return {**g, "suggested_speech": glance_speech(g, "normal") if g else ""} if g else {"error": "시장 데이터를 가져오지 못했어요"}
    if name == "get_kr_market":
        fx = await market.fx()
        jp, eu = await market.fx_cross("jpy"), await market.fx_cross("eur")
        return {"indices": [i.model_dump() for i in await market.kr_indices()],
                "usdkrw": fx.model_dump() if fx else None, "jpykrw_per100": jp.model_dump() if jp else None,
                "eurkrw": eu.model_dump() if eu else None,
                "kr_rates": [{**r, "period_end": str(r["period_end"])} for r in await market.market_rates()],
                "note": "환율은 전 영업일 기준. 엔화는 100엔당 원. kr_rates 는 서울 외환시장 종가 환율과 국고채 3년·10년 금리(%)"}
    if name == "get_schedule":
        code = market.resolve_code(args.get("stock", "")) if args.get("stock") else None
        kr = await upcoming(args.get("stock", ""), code)
        br = await market.base_rate()
        return {"korea": [{**e, "date": e["date"].isoformat(),
                           "impacts": [{**i, "name": kr["names"].get(i["code"], i["code"])} for i in e["impacts"]]}
                          for e in kr["events"][:4]],
                "suggested_speech": kr["text"],
                "us": [e.model_dump() for e in await market.schedule()],
                "base_rate": ({**br, "asof": str(br["asof"]), "since": str(br["since"])} if br else None),
                "us_rate": _us_rate()}
    if name == "end_conversation":
        return {"ok": True}
    return {"error": "알 수 없는 도구"}


# 짧게 거절만 하는 말 ("더 궁금한 거 있으세요?"에 "없어요·아니요·괜찮아"): 문장 전체가 이것뿐일 때만 끝냄
_END_SOFT = re.compile(r"^(이제)?(끝|끝이야|아니|아니요|아뇨|아니오|없어|없어요|없음|없습니다|괜찮아|괜찮아요|괜찮습니다|딱히|딱히없어요?|아니없어요?|아니요없어요|아니괜찮아요?|다음에|나중에)$")


def _wants_end(text: str) -> bool:
    t = re.sub(r"[\s,.!?~]", "", text)
    t = re.sub(r"^(헤이)?(키바|기바)(야)?", "", t)
    if re.search(r"어떻게|fomc|연준|금리|예수금", t, re.I):  # 'FOMC 어떻게 됐어'의 '됐어'는 끝내는 말이 아님 (12/11)
        return False
    return (any(w in t for w in END_WORDS) and len(t) <= 15) or bool(_END_SOFT.match(t)) or bool(re.fullmatch(r"(꺼|꺼라|꺼줘|꺼주세요|꺼줄래|끄자|끄기|ㄲ)(요)?", t))


def _wants_order(text: str, stock: bool = False) -> bool:
    # "팔아야 할까", "사도 될까"는 주문이 아니라 판단 질문: 정보만 답하는 쪽(_ADVICE)으로 보냄
    # stock: 종목 이름이 문장에 그대로 있음 ('하이닉스 정리해 줘'를 매도로)
    return order_intent.wants_order(text, stock) and not _ADVICE.search(text)


ORDER_REPLY = "주문은 키바가 대신 넣지 않아요. 키바 화면에서 '삼성전자 3주 18만 원에 사 줘'처럼 말하면 주문 화면을 채워 드리고, 마지막 확인은 직접 눌러 주세요."
END_REPLY = "네, 대화를 마칠게요. 언제든 다시 불러 주세요."


# ---------- 규칙 기반 (LLM 없을 때) ----------
# "사도 돼?", "팔까?" 같은 매매 판단 질문: 추천·예측은 하지 않고 정보만 (주문 요청 '사줘'는 주문 화면 흐름이 따로 처리)
_ADVICE = re.compile(r"(사도\s?(돼|되|될까)|살까|사야\s?(돼|할까|하나)|팔까|팔아야|팔아도\s?(돼|될까)|매수해도|매도해도|들어가도\s?(돼|될까)|추천해|오를까|내릴까|떨어질까|전망|어떻게\s?될까|가도\s?(돼|될까)|괜찮을까)")
ADVICE_LINE = "사고팔지는 직접 판단하셔야 해요. 대신 지금 정보를 알려 드릴게요."


# 자주 묻는 투자 용어: (보통, 쉽게)
TERMS = {
    "per": ("PER은 주가가 회사 1년 이익의 몇 배인지 나타내는 숫자예요.", "PER은 회사가 1년에 버는 돈에 비해 주식 값이 몇 배인지 보는 숫자예요."),
    "pbr": ("PBR은 주가가 회사 순자산의 몇 배인지 나타내는 숫자예요.", "PBR은 회사가 가진 재산에 비해 주식 값이 몇 배인지 보는 숫자예요."),
    "eps": ("EPS는 주식 한 주가 1년에 번 순이익이에요.", "EPS는 주식 한 주가 1년 동안 번 돈이에요."),
    "roe": ("ROE는 회사가 자기 돈으로 1년에 얼마나 이익을 냈는지 비율로 본 거예요.", "ROE는 회사가 가진 돈으로 얼마나 잘 벌었는지 보는 숫자예요."),
    "공매도": ("공매도는 주식을 빌려서 먼저 팔고, 나중에 다시 사서 갚는 거래예요.", "공매도는 주식을 빌려서 먼저 팔고, 나중에 사서 돌려주는 거래예요."),
    "hbm": ("HBM은 인공지능 서버에 쓰이는 고성능 메모리 반도체예요.", "HBM은 인공지능 컴퓨터에 들어가는 아주 빠른 메모리 칩이에요."),
    "공시": ("공시는 회사가 투자자에게 중요한 일을 공식적으로 알리는 거예요.", "공시는 회사가 중요한 일을 모두에게 공식적으로 알리는 거예요."),
    "순매수": ("순매수는 산 금액이 판 금액보다 많다는 뜻이에요.", "순매수는 판 것보다 산 게 더 많다는 뜻이에요."),
    "순매도": ("순매도는 판 금액이 산 금액보다 많다는 뜻이에요.", "순매도는 산 것보다 판 게 더 많다는 뜻이에요."),
    "시가총액": ("시가총액은 주가에 전체 주식 수를 곱한 회사의 시장 가치예요.", "시가총액은 회사 주식을 전부 합친 값이에요."),
    "배당": ("배당은 회사가 번 돈의 일부를 주주에게 나눠 주는 거예요.", "배당은 회사가 번 돈을 주식 가진 사람에게 나눠 주는 거예요."),
    "유상증자": ("유상증자는 회사가 새 주식을 팔아 돈을 모으는 거예요.", "유상증자는 회사가 주식을 새로 만들어 팔아서 돈을 모으는 거예요."),
    "무상증자": ("무상증자는 주주에게 새 주식을 공짜로 나눠 주는 거예요.", "무상증자는 주식 가진 사람에게 주식을 공짜로 더 주는 거예요."),
    "액면분할": ("액면분할은 주식 한 주를 여러 주로 쪼개는 거예요. 회사 가치는 그대로예요.", "액면분할은 주식 한 주를 여러 개로 쪼개는 거예요. 전체 값은 그대로예요."),
    "기준금리": ("기준금리는 한국은행이 정하는 금리로, 다른 금리의 기준이 돼요.", "기준금리는 한국은행이 정하는 돈 빌리는 값의 기준이에요."),
    "환율": ("환율은 다른 나라 돈과 바꾸는 비율이에요.", "환율은 우리 돈을 다른 나라 돈으로 바꿀 때의 값이에요."),
    "코스피": ("코스피는 유가증권시장 전체 종목의 주가 흐름을 나타내는 지수예요.", "코스피는 우리나라 큰 회사들 주식 값이 전체로 오르는지 내리는지 보여 주는 숫자예요."),
    "코스닥": ("코스닥은 중소·기술 기업이 많은 시장의 지수예요.", "코스닥은 작은 회사와 기술 회사 주식이 모인 시장이에요."),
    "나스닥": ("나스닥은 기술주가 많은 미국 주식시장과 그 지수예요.", "나스닥은 미국 기술 회사들이 많이 모인 주식시장이에요."),
    "fomc": ("FOMC는 미국 기준금리를 정하는 연준 회의예요.", "FOMC는 미국이 금리를 정하는 회의예요."),
    "cpi": ("CPI는 소비자물가지수로, 생활 물가가 얼마나 올랐는지 보여 줘요.", "CPI는 물건 값이 얼마나 올랐는지 보여 주는 숫자예요."),
    "etf": ("ETF는 지수나 여러 종목을 묶어 주식처럼 사고파는 상품이에요.", "ETF는 여러 주식을 한 바구니에 담아 한 번에 사고팔 수 있게 만든 거예요."),
    "호가": ("호가는 사려는 사람과 팔려는 사람이 부른 가격이에요.", "호가는 사고 싶은 값과 팔고 싶은 값이에요."),
    "시장가": ("시장가 주문은 가격을 정하지 않고 지금 거래되는 가격으로 바로 사고파는 주문이에요.", "시장가는 값을 안 정하고 지금 값으로 바로 사고파는 거예요."),
    "지정가": ("지정가 주문은 내가 정한 가격에만 사고파는 주문이에요.", "지정가는 내가 정한 값에서만 사고파는 거예요."),
    "평가손익": ("평가손익은 산 가격과 지금 가격의 차이를 금액으로 계산한 거예요.", "평가손익은 산 가격과 지금 가격의 차이를 돈으로 나타낸 거예요."),
    "수익률": ("수익률은 산 금액에 비해 지금 평가금액이 몇 퍼센트 달라졌는지예요.", "수익률은 산 금액보다 지금 얼마나 늘거나 줄었는지 보는 숫자예요."),
    "변동성": ("변동성은 주가가 평소에 얼마나 크게 오르내리는지예요.", "변동성은 주식 값이 평소에 얼마나 크게 오르내리는지예요."),
    "예수금": ("예수금은 계좌에 들어 있는, 주식을 사지 않은 현금이에요.", "예수금은 계좌에 남아 있는 현금이에요."),
    "반도체": ("반도체는 전자기기의 두뇌와 기억 장치에 쓰이는 부품이에요.", "반도체는 휴대폰과 컴퓨터 안에 들어가는 작은 칩이에요."),
}
_TERM_Q = re.compile(r"(뭐야|뭔가요|뭐예요|뭐에요|무슨\s?뜻|뜻이\s?뭐|뜻\s?알려|란\s?뭐|이란|설명해)")


def _term_answer(message: str, mode: Mode) -> str | None:
    if not _TERM_Q.search(message):
        return None
    t = message.replace(" ", "").lower()
    hit = next((k for k in sorted(TERMS, key=len, reverse=True) if k in t), None)
    if hit:
        return TERMS[hit][1 if mode == "easy" else 0]
    return None


# 현금 질문: "예수금 얼마야", "주문 가능 금액", "현금 얼마 있어", "잔액 알려줘" ('현금흐름'은 용어라 뺌)
CASH_Q = re.compile(r"예수금|주문\s?가능\s?(금액|현금|돈)|현금(?!\s?흐름)|잔액|살\s?수\s?있는\s?돈")


def cash_line(c: dict) -> str:
    """키움 예수금 조회값을 듣기 좋은 한두 문장으로 (숫자는 speech.krw)."""
    parts = []
    if "cash" in c:
        parts.append(f"예수금은 {krw(c['cash'])}")
    if "orderable" in c:
        parts.append(f"주문 가능 금액은 {krw(c['orderable'])}")
    msg = "지금 " + ", ".join(parts) + "이에요."
    if "d2" in c and "cash" in c and abs(c["d2"] - c["cash"]) >= 1:
        msg += f" 결제가 끝나는 이틀 뒤 기준으로는 {krw(c['d2'])}이에요."
    return msg


async def rule_based(message: str, mode: Mode) -> tuple[str, list[str]]:
    t0 = message.replace(" ", "")
    if re.search(r"목표가|목표주가|적정주가|적정가|얼마까지\s?(오를|갈|떨어)", t0):
        return "목표가나 앞으로의 주가 예측은 말씀드리지 않아요. 지금 시세와 오늘 소식은 바로 알려 드릴 수 있어요.", []
    if "자동매매" in t0:
        return "자동매매는 키바가 하지 않아요. 주문은 영웅문 화면에서 직접 확인해 주세요.", []
    term = _term_answer(message, mode)
    if term and not market.resolve_code(message):
        return term, []
    if re.search(r"(내일|다음\s?주|앞으로|나중에).{0,10}(오를|내릴|떨어질|오르|갈까|될까)|(오를|내릴|떨어질)까", message):
        rest = re.sub(r"(내일|다음\s?주|앞으로|나중에)", "", _ADVICE.sub("어때", message))
        r, tools = await rule_based(rest, mode) if rest != message else ("", [])
        head = "앞으로의 주가는 키바도 알 수 없어요."
        return (f"{head} 대신 지금 정보를 알려 드릴게요. {r}" if r and "못 알아들었" not in r else f"{head} 궁금한 종목의 시세와 오늘 소식은 바로 알려 드릴게요."), tools
    if _ADVICE.search(message):
        rest = _ADVICE.sub("어때", message)
        r, tools = await rule_based(rest, mode) if rest != message else ("", [])
        if not r or "못 알아들었" in r:
            return "사고팔지는 직접 판단하셔야 해요. 궁금한 종목 이름을 말씀해 주시면 시세와 오늘 소식을 알려 드릴게요.", tools
        return f"{ADVICE_LINE} {r}", tools
    t = message.replace(" ", "")
    code = market.resolve_code(message)
    if code and (PF_RE.search(t) or re.search(r"내\s?종목|업종|섹터|테마", message)):
        nm = market.name_of(code).replace(" ", "")
        if not nm or nm.lower() not in t.lower():  # "제일 많이 오른 종목은"이 비슷한 이름 종목으로 잡히던 것
            code = None

    if not code and re.search(r"(오늘|어제보다|하루).{0,6}(얼마|벌|잃|손익|수익|늘|줄)|얼마나\s?(벌|잃)|오늘\s?(손익|수익)", message):
        hs = await market.holdings(stale_ok=30)
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
        day = sum(h.value * h.change_rate / (100 + h.change_rate) for h in hs if h.change_rate > -100)
        total = sum(h.value for h in hs) or 1
        rate = day / max(total - day, 1) * 100
        if mode == "easy":
            return f"오늘 갖고 계신 주식은 어제보다 {krw_approx(abs(day))} {'늘었어요' if day >= 0 else '줄었어요'}.", ["get_portfolio"]
        cost = sum(h.qty * h.avg_price for h in hs) or 0
        ret = (total / cost - 1) * 100 if cost else 0.0
        movers = sorted((h for h in hs if abs(h.change_rate) >= 0.05), key=lambda h: -abs(h.change_rate))[:3]
        extra = f" 지금 평가금액은 {krw_approx(total)}이고, 산 값과 비교한 전체 수익률은 {'플러스' if ret >= 0 else '마이너스'} {pct(ret)}예요." if cost else ""
        if movers:
            extra += " 오늘 많이 움직인 종목은 " + ", ".join(f"{h.name} {pct(h.change_rate)} {'상승' if h.change_rate >= 0 else '하락'}" for h in movers) + "이에요."
        return f"오늘 내 주식은 어제보다 {krw_approx(abs(day))} {'늘었어요' if day >= 0 else '줄었어요'}.{'' if abs(rate) < 0.05 else ' ' + pct(rate) + (' 올랐어요.' if day >= 0 else ' 떨어졌어요.')}{extra}", ["get_portfolio"]
    if not code and re.search(r"(외국인|기관).{0,6}(뭐|어떤|무슨|어느).{0,6}(샀|사|팔|팔았)|(외국인|기관).{0,4}(많이)?\s?(산|판)\s?(거|종목)", message):
        hs = await market.holdings(stale_ok=30)
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_investor_flow"]
        who = "orgn" if "기관" in t else "frgn"
        whon = "기관" if who == "orgn" else "외국인"
        rows = await asyncio.gather(*(market.investor_flow(h.code) for h in hs[:6]))
        vals = [(h.name, (r[0].get(who, 0) if r else 0) * 1_000_000) for h, r in zip(hs[:6], rows)]
        vals = [v for v in vals if abs(v[1]) >= 100_000_000]
        if not vals:
            return f"갖고 계신 종목에서 오늘 {whon}의 큰 매매는 아직 없어요.", ["get_investor_flow"]
        buy = max(vals, key=lambda v: v[1]); sell = min(vals, key=lambda v: v[1])
        parts = []
        if buy[1] > 0:
            parts.append(f"{josa(buy[0], '을를')} {krw_approx(buy[1])}어치 {'산 것보다 더 많이 샀어요' if mode == 'easy' else '순매수했어요'}.")
        if sell[1] < 0:
            parts.append(f"{josa(sell[0], '은는' if parts else '을를')} {krw_approx(-sell[1])}어치 {'산 것보다 더 많이 팔았어요' if mode == 'easy' else '순매도했어요'}.")
        return f"오늘 {whon}{'은' if whon == '외국인' else '은'} 내 종목 중 " + " ".join(parts), ["get_investor_flow"]
    if not code and re.search(r"시장\s?(요약|어때|어땠|상황|분위기)|시황|증시\s?(요약|어때|상황)|장\s?(어때|어땠|분위기)", message) and not re.search(r"미국|해외|나스닥|뉴욕", message):
        g = await market.market_glance()
        if g and g.get("kospi"):  # 키움 시장 데이터가 있으면 '오늘의 시장 한눈에'로 (오른·떨어진 종목 수, 강한 테마, 외국인 매매)
            from .analysis.glance import glance_speech
            hs = await market.holdings(stale_ok=30)
            return glance_speech(g, mode, {h.name for h in hs}), ["get_market_glance"]
        idx = await market.kr_indices()
        if not idx:
            return "코스피·코스닥 지수를 가져오지 못했어요.", ["get_kr_market"]
        if mode == "easy":
            return " ".join(f"{josa(i.name, '은는')} {move(i.change_rate)}." for i in idx), ["get_kr_market"]
        return "오늘 시장은 " + ", ".join(f"{i.name} {i.value:,.2f}, {move(i.change_rate, False)}" for i in idx) + "이에요.", ["get_kr_market"]
    if not code and re.search(r"관심\s?종목", message):
        wl = storage.get_settings("demo").watchlist
        qs = [q for q in await asyncio.gather(*(market.quote(c) for c in wl)) if q]
        if not qs:
            return "관심 종목 시세를 아직 가져오지 못했어요.", ["get_quote"]
        if mode == "easy":
            return "관심 종목이에요. " + " ".join(f"{josa(q.name, '은는')} {move(q.change_rate)}." for q in qs[:4]), ["get_quote"]
        return "관심 종목이에요. " + " ".join(f"{josa(q.name, '은는')} {krw(q.price)}, {move(q.change_rate)}." for q in qs[:4]), ["get_quote"]
    if re.search(r"(실적|배당|주총|주주총회|어닝).{0,8}(언제|일정|며칠|날짜)", message):
        return "회사별 실적·배당 날짜는 아직 키바가 불러오지 않아요. 영웅문 종목 화면에서 확인해 주세요. 경제 발표 일정은 '이번 주 일정 알려줘'라고 물어보시면 돼요.", ["get_schedule"]
    if CASH_Q.search(message) and not code:
        c = await market.cash()
        if "cash" not in c and "orderable" not in c:
            return "예수금은 지금 불러오지 못했어요. 영웅문 계좌 화면에서 확인해 주세요.", ["get_cash"]
        return cash_line(c), ["get_cash"]
    if code and re.search(r"시가총액|시총|per|pbr|52주|거래량|배당률", message.lower()) and not _TERM_Q.search(message):
        q = await market.quote(code)
        name = q.name if q else market.name_of(code)
        tail = (f" 지금 가격은 {krw(q.price)}, {move(q.change_rate)}." if q else "")
        return f"{name}의 그 값은 아직 키바가 불러오지 않아요.{tail}", ["get_quote"]
    if "브리핑" in t and not code and not any(k in t for k in ["언제", "몇시", "설정", "바꿔", "그만", "멈춰", "끝"]):
        b = await build_briefing("demo", mark=False)
        return (b.script or "지금은 전해 드릴 새 소식이 없어요."), ["get_briefing"]

    if code and market_is_us(code) and not any(k in t for k in ["수익", "손익", "몇주", "갖고", "보유"]):  # 테슬라·엔비디아 등 개별 미국 종목은 지수 질문보다 먼저
        q = await market.quote(code)
        if not q:
            return "미국 종목 시세를 가져오지 못했어요.", ["get_quote"]
        fix = ""
        if re.search(r"왜\s?(떨어|내려|빠|하락)", message) and q.change_rate > 0:
            fix = "사실 오늘은 올랐어요. "
        elif re.search(r"왜\s?(올라|오른|상승|뛰)", message) and q.change_rate < 0:
            fix = "사실 오늘은 떨어졌어요. "
        why = " 미국 종목의 움직임 이유는 아직 분석하지 않아요." if "왜" in t else ""
        mv = move(q.change_rate)
        return f"{fix}{josa(q.name, '은는')} 지금 {price_text(q.price, q.currency)}, 오늘 {mv}.{why}", ["get_quote"]
    cross = "jpy" if re.search(r"엔화|엔\s?환율|일본\s?돈|원엔", t) else "eur" if re.search(r"유로", t) else None
    if cross and not code:
        fx = await market.fx_cross(cross)
        if not fx:
            return ("엔화" if cross == "jpy" else "유로") + " 환율은 지금 가져오지 못했어요. 원·달러 환율은 알려 드릴 수 있어요.", ["get_fx"]
        unit = "100엔에" if cross == "jpy" else "1유로에"
        return f"{'원·엔' if cross == 'jpy' else '원·유로'} 환율은 전 영업일 기준 {unit} {fx.value:,.1f}원이고, {move(fx.change_rate)}.", ["get_fx"]
    if re.search(r"국고채|국채", t) and not code and not re.search(r"미국|일본|중국|독일", t):
        rates = [r for r in await market.market_rates() if r["unit"] == "%"]
        if not rates:
            return "국고채 금리는 지금 가져오지 못했어요.", ["get_kr_market"]
        want = [r for r in rates if r["label"].split()[-1] in t] or rates
        return "최근 거래일 기준 " + market_rates_speech(want), ["get_kr_market"]
    # 미국 금리 결과 (12/10: '미국 금리 얼마야'·'FOMC 결과'에 답이 없던 것). 다음 일정을 묻는 말(언제·다음·일정)은 아래 일정 답으로
    if re.search(r"미국|연준|fomc|파월", t.lower()) and (re.search(r"금리|결과|결정|올렸|내렸|동결|인상|인하", t) or (re.search(r"연준|fomc|파월", t.lower()) and re.search(r"어떻게\s?됐|어땠|어때|됐어|됐나|나왔", t))) and not re.search(r"언제|다음|일정|발표일|며칠", t):
        from .clients.calendar import us_rate_speech
        sp = us_rate_speech(mode)
        if sp:
            return sp, ["get_schedule"]
    if any(k in t for k in ["환율", "달러", "원달러", "원화"]) and not code:
        fx = await market.fx()
        if not fx:  # FRED 가 없으면 팀 DB 의 서울 외환시장 종가로
            usd = next((r for r in await market.market_rates() if r["unit"] == "KRW"), None)
            if usd:
                return f"원·달러 환율은 최근 거래일 서울 외환시장 마감 기준 1달러에 {usd['value']:,.1f}원이에요.", ["get_fx"]
            return "환율 데이터는 아직 연결되어 있지 않아요.", ["get_fx"]
        return f"원·달러 환율은 전 영업일 기준 1달러에 {fx.value:,.1f}원이고, {move(fx.change_rate)}.", ["get_fx"]
    if any(k in t for k in ["코스피", "코스닥", "국내증시", "국내시장", "우리나라증시", "한국증시", "지수"]) and not any(k in t for k in ["미국", "나스닥", "해외"]):
        idx = await market.kr_indices()
        want = [i for i in idx if i.name in t] or idx
        if not want:
            return "코스피·코스닥 지수를 가져오지 못했어요.", ["get_kr_market"]
        if mode == "easy":
            return " ".join(f"{josa(i.name, '은는')} {i.value:,.0f}, 오늘 {move(i.change_rate)}." for i in want), ["get_kr_market"]  # 쉬운 말이어도 지수 값·등락률은 넣음 (12/9 점검)
        return " ".join(f"{josa(i.name, '은는')} {i.value:,.2f}, 오늘 {move(i.change_rate)}." for i in want), ["get_kr_market"]
    if not (code and not market_is_us(code)) and (any(k in t for k in ["미국", "나스닥", "해외", "뉴욕", "s&p"]) or re.search(r"다우(?!기술|데이타|데이터)", t)) and not re.search(r"언제|일정|발표|결정|회의", t):  # '다우기술'은 국내 종목, 일정 질문은 아래 일정으로
        idx = await market.overseas()
        if not idx:
            return "미국 증시 데이터는 아직 연결되어 있지 않아요.", ["get_overseas_market"]
        if mode == "easy":
            nq = next((i for i in idx if "나스닥" in i.name), None) if "나스닥" in t else None
            if nq:  # '나스닥 어때'처럼 콕 집어 물으면 그 지수를 숫자와 함께
                return f"{nq.name} 지수는 어젯밤 {nq.value:,.0f}, {move(nq.change_rate)}.", ["get_overseas_market"]
            avg = sum(i.change_rate for i in idx) / len(idx)
            return f"미국 주식시장은 어젯밤 평균 {move(avg)}.", ["get_overseas_market"]
        return "미국 증시는 " + ", ".join(f"{i.name} {move(i.change_rate, False)}" for i in idx) + "을 기록했어요.", ["get_overseas_market"]
    if "금리" in t and any(k in t for k in ["몇", "얼마", "지금", "현재", "기준금리는", "기준금리가"]) and not any(k in t for k in ["언제", "발표", "결정일", "일정"]):
        br = await market.base_rate()
        if not br:
            return "기준금리 데이터는 아직 연결되어 있지 않아요.", ["get_schedule"]
        return base_rate_speech(br, mode), ["get_schedule"]
    if not code and re.search(r"실업|고용|성장률|gdp|경제지표|경기지표", t.lower()) and not any(k in t for k in ["언제", "발표일", "일정"]):
        rows = await market.macro()
        want = [r for r in rows if r["label"][:2] in t] or rows
        if not want:
            return "경제 지표 데이터는 아직 연결되어 있지 않아요.", ["get_schedule"]
        return macro_speech(mode, want), ["get_schedule"]
    if any(k in t for k in ["일정", "발표", "언제", "금통위", "금리결정", "이벤트"]):
        if re.search(r"이번주|금주|이번한주|다음주|다다음주", t) and not re.search(r"미국|연준|fomc|파월|금리|물가", t.lower()):
            # "이번 주 일정": 7일 안의 미국·국내 일정만, 중요한 것 셋까지 (45일 안 국내 일정이 섞이던 것)
            from datetime import date as _date
            from .analysis.event_impact import spoken_date
            hs = await market.holdings(stale_ok=30)
            kr, us = await asyncio.gather(market.kr_schedule([h.code for h in hs]), market.schedule())
            held = {h.name for h in hs}
            def macro_or_mine(e):  # 다른 회사의 유상증자·상장 같은 일정은 빼고, 경제 발표나 내 종목 일정만
                return not re.search(r"유상증자|무상증자|납입|상장|청약|공모|배정|감자|합병", e["title"]) or any(n in e["title"] for n in held)
            # 기간: 이번 주 = 오늘부터 7일, 다음 주 = 다음 월요일~일요일 (12/10: '다음 주 일정'에 오늘·다다음 주 일정이 나오던 것)
            from datetime import timedelta as _td
            td = _date.today()
            if "다다음주" in t:
                lo = td + _td(days=14 - td.weekday()); hi = lo + _td(days=6); label = "다다음 주"
            elif "다음주" in t:
                lo = td + _td(days=7 - td.weekday()); hi = lo + _td(days=6); label = "다음 주"
            else:
                lo, hi, label = td, td + _td(days=7), "이번 주"
            def _d(x):  # 미국 일정 날짜는 '오늘'·'내일'·'모레'·'12월 17일'처럼 말로 옴
                if isinstance(x, _date):
                    return x
                x = str(x)
                rel = {"오늘": 0, "내일": 1, "모레": 2}
                if x in rel:
                    return td + _td(days=rel[x])
                m = re.match(r"(\d{1,2})월\s*(\d{1,2})일", x)
                if m:
                    d = _date(td.year, int(m.group(1)), int(m.group(2)))
                    return d if d >= td - _td(days=30) else _date(td.year + 1, d.month, d.day)
                try:
                    return _date.fromisoformat(x[:10])
                except ValueError:
                    return None
            items = [f"{spoken_date(d)} {e.title}" for e in us if (d := _d(e.date)) and lo <= d <= hi and re.search(r"연준|FOMC|금리|CPI|물가|고용", e.title)][:2]
            items += [f"{spoken_date(e['date'])} {e['title']}" for e in kr if lo <= e["date"] <= hi and macro_or_mine(e)][:3 - len(items)]
            if not items:
                return f"{label}에는 큰 경제 발표 일정이 없어요.", ["get_schedule"]
            return f"{label} 중요한 일정은 " + ieyo(", ".join(items)) + ".", ["get_schedule"]
        if re.search(r"미국|연준|fomc|파월", t.lower()):
            allev = await market.schedule()
            fed_q = re.search(r"연준|fomc|파월", t.lower())
            if fed_q and not any(re.search(r"FOMC|연준", e.title) for e in allev):  # 일정 목록(앞으로 7일)에 없으면 연준 일정표에서 다음 결정일 (12/11: 'FOMC 언제야'에 고용보고서를 답하던 것)
                from datetime import date as _today_d
                from .clients.calendar import FOMC_DECISIONS
                nxt = next((d for d in FOMC_DECISIONS if d >= _today_d.today()), None)
                if nxt:
                    return f"다음 미국 FOMC 금리 결정은 {nxt.month}월 {nxt.day}일(미국 시간)이에요.", ["get_schedule"]
            ev = ([e for e in allev if re.search(r"금리|FOMC|연준", e.title)] if re.search(r"금리|연준|fomc|파월", t.lower()) else []) or [e for e in allev if re.search(r"미국|연준|FOMC|CPI|고용", e.title)] or allev
            if ev:
                return " ".join(f"{_when(e.date)} {e.title} 일정이 있어요." for e in ev[:2]), ["get_schedule"]
        kr = await upcoming(message, code, mode)
        if kr["text"]:
            return kr["text"], ["get_schedule"]
        ev = await market.schedule()
        if not ev:
            return "다가오는 경제 일정 데이터는 아직 연결되어 있지 않아요.", ["get_schedule"]
        return " ".join(f"{_when(e.date)} {e.title} 일정이 있어요." for e in ev[:2]), ["get_schedule"]
    if code and any(k in t for k in ["수급", "외국인", "기관", "개인", "누가사", "누가팔"]):
        q = await market.quote(code)
        name = q.name if q else market.name_of(code)
        fl = flow.flow_speech(await market.investor_flow(code), easy=mode == "easy")
        if not fl:
            return f"{name} 투자자별 매매 정보는 아직 가져오지 못했어요.", ["get_investor_flow"]
        return f"{name} 매매 동향이에요. {fl}", ["get_investor_flow"]
    if code and any(k in t for k in ["왜", "이유", "원인", "예전", "과거", "비슷한"]):
        r = await move_reason(code, mode)
        if not r["text"]:
            return "시세를 가져오지 못했어요.", ["get_move_reason"]
        return f"{josa(r['name'], '은는')} 오늘 {move(r['change_rate'])}. {r['text']}", ["get_move_reason"]
    if code and "공시" in t:
        q = await market.quote(code)
        d = await market.disclosures([code])
        name = q.name if q else market.name_of(code)
        if not d:
            return f"{name}의 최근 공시는 없어요.", ["get_disclosures"]
        return f"{name} 최근 공시는 {ieyo(plain_disclosure(d[0].title) + ' 발표') if mode == 'easy' else ieyo(spoken_disclosure(d[0].title))}.", ["get_disclosures"]
    if code and any(k in t for k in ["뉴스", "소식", "이슈"]):
        q = await market.quote(code)
        n = await market.news(code, q.name if q else market.name_of(code))
        name = q.name if q else market.name_of(code)
        if not n:
            return f"{name} 관련 새 소식은 아직 없어요.", ["get_news"]
        h = headline(n[0].title)
        if name and h.replace(" ", "").startswith(name.replace(" ", "")):  # "삼성전자 최신 소식이에요. 삼성전자, …" 이름이 두 번 나오던 것
            h = h[len(name):].lstrip(" ,.:·-") or h
        return f"{name} 최신 소식이에요. {h}.", ["get_news"]
    if not code and any(k in t for k in ["뉴스", "소식", "이슈"]) and (any(k in t for k in ["내", "보유", "갖고", "종목"]) or re.fullmatch(r"(오늘|요즘|최근|새)?(뉴스|소식|이슈)(알려줘|알려줄래|뭐있어|있어|있나|좀|해줘)?\??", t)):
        hs = await market.holdings(stale_ok=30)
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_news"]
        items = await market.news_for([(h.code, h.name) for h in hs[:5]])
        if not items:
            return "갖고 계신 종목의 새 소식은 아직 없어요.", ["get_news"]
        names, seen, picked = {h.code: h.name for h in hs}, set(), []
        for i in items:  # 종목마다 1건씩, 최대 3종목
            if i.code not in seen:
                seen.add(i.code); picked.append(i)
        def line(i):
            n, h = names.get(i.code, ""), headline(i.title)
            h = h[len(n):].lstrip(" ,.:·-") if n and h.replace(" ", "").startswith(n.replace(" ", "")) else h
            return f"{n}, {h}."
        return "내 종목 소식이에요. " + " ".join(line(i) for i in picked[:3]), ["get_news"]
    if not code and "공시" in t and any(k in t for k in ["내", "보유", "갖고", "종목"]):
        hs = await market.holdings(stale_ok=30)
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_disclosures"]
        names = {h.code: h.name for h in hs if not market_is_us(h.code)}
        d = await market.disclosures(list(names)[:8])
        if not d:
            return "갖고 계신 종목의 최근 공시는 없어요.", ["get_disclosures"]
        seen, picked = set(), []
        for i in d:
            if i.code not in seen:
                seen.add(i.code); picked.append(i)
        say = lambda i: (plain_disclosure(i.title) + " 발표") if mode == "easy" else spoken_disclosure(i.title)
        return "내 종목 최근 공시예요. " + " ".join(f"{names.get(i.code, '')}, {say(i)}." for i in picked[:3]), ["get_disclosures"]
    if not code and PF_RE.search(t):
        hs = await market.holdings(stale_ok=30)
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
        return portfolio_detail(t, hs, mode), ["get_portfolio"]
    if QTY_RE.search(message) and not any(k in t for k in ["수익", "손익", "벌", "잃"]) or (not code and LIST_RE.search(message)):
        hs = await market.holdings(stale_ok=30)
        if not code:
            if not hs:
                return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
            return "지금 갖고 계신 건 " + ", ".join(f"{h.name} {h.qty}주" for h in hs) + "예요.", ["get_portfolio"]
        h = next((x for x in hs if x.code == code), None)
        if not h:
            q = await market.quote(code)
            return f"{josa(q.name if q else market.name_of(code), '은는')} 갖고 계신 주식이 없어요.", ["get_portfolio"]
        if mode == "investor":
            return f"{h.name} {h.qty}주, 평균 {krw_round(h.avg_price)}, 평가금액 {krw_approx(h.value)}.", ["get_portfolio"]
        tail = f"지금 가격으로 {krw_approx(h.value)}어치예요." if mode == "easy" else f"평균 {krw_round(h.avg_price)}에 사셨고, 평가금액은 {krw_approx(h.value)}이에요."
        return f"{josa(h.name, '은는')} {h.qty}주 갖고 계세요. {tail}", ["get_portfolio"]
    if code:
        q = await market.quote(code)
        if not q or not q.name or not q.price:
            return "시세를 가져오지 못했어요.", ["get_quote"]
        hs = {h.code: h for h in await market.holdings(stale_ok=30)}
        h = hs.get(code)
        if mode == "easy":  # 쉽게(일상적인 말): 퍼센트·용어 없이, 숫자는 둘까지
            msg = f"{q.name} 한 주는 지금 {price_text(q.price, q.currency)}이에요. 어제보다 {move(q.change_rate)}."
            if h:
                msg += f" 갖고 계신 걸 다 합치면 처음 샀을 때보다 {gain(_pnl(h))}."
        elif mode == "investor":  # (화면에서는 안 씀) 숫자 위주
            msg = f"{q.name} {price_text(q.price, q.currency)}, 전일 대비 {move(q.change_rate, False)}."
            if h:
                msg += f" 보유 {h.qty}주, 평균 단가 {krw_round(h.avg_price)}, 수익률 {pct(h.profit_rate)} {'수익' if h.profit_rate >= 0 else '손실'}, 평가손익 {signed_krw(_pnl(h))}."
        else:  # 자세히: 자연스러운 문장에 퍼센트·평균 단가·내 돈
            msg = f"{josa(q.name, '은는')} 지금 {price_text(q.price, q.currency)}이에요. 어제보다 {move(q.change_rate)}."
            if h:
                msg += f" 갖고 계신 {h.qty}주는 평균 {krw_round(h.avg_price)}에 사셨고, 수익률은 {'플러스' if h.profit_rate >= 0 else '마이너스'} {pct(h.profit_rate)}, {gain(_pnl(h))}."
        return msg, ["get_quote"]
    if any(k in t for k in ["수익", "잔고", "보유", "내주식", "내종목", "자산", "계좌", "포트폴리오", "움직인"]):
        hs = await market.holdings(stale_ok=30)
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
        total = sum(h.value for h in hs)
        day = sum(h.value - h.value / (1 + h.change_rate / 100) for h in hs)
        cost = sum(h.value / (1 + h.profit_rate / 100) for h in hs if h.profit_rate > -100)
        pr = (total / cost - 1) * 100 if cost else 0.0
        best = max(hs, key=lambda h: h.change_rate)
        worst = min(hs, key=lambda h: h.change_rate)
        if best.change_rate > 0:
            pick = f"가장 많이 오른 종목은 {josa_ro(best.name)}, {move(best.change_rate)}."
        else:
            pick = f"오늘은 오른 종목이 없고, {josa(worst.name, '이가')} {move(worst.change_rate)}."
        if mode == "easy":  # 쉽게: 용어 없이, 숫자는 둘까지
            top = f"오늘은 {josa(best.name, '이가')} 가장 많이 올랐어요." if best.change_rate > 0 else f"오늘은 {josa(worst.name, '이가')} 가장 많이 떨어졌어요."
            msg = f"가진 주식을 지금 다 합치면 {krw_approx(total)}이에요. 처음 샀을 때보다 {gain(total - cost)}. {top}"
        elif mode == "investor":  # (화면에서는 안 씀) 숫자 위주
            msg = (f"평가금액 {krw_approx(total)}, 누적 수익률 {pct(pr)} {'수익' if pr >= 0 else '손실'}, 평가손익 {signed_krw(total - cost)}. "
                   f"당일 손익 {signed_krw(day)}. 최대 상승 {best.name} {move(best.change_rate, False)}, 최대 하락 {worst.name} {move(worst.change_rate, False)}.")
        else:  # 자세히: 쉬운 문장에 퍼센트와 내 돈
            from .briefing import before_open
            dw = "지난 거래일" if before_open() else "오늘"
            msg = f"지금 계좌는 {krw_approx(total)}이에요. 산 값보다 {pct(pr)}, {gain(total - cost)}. {dw} 하루로는 {gain(day)}. {pick}"
        return msg, ["get_portfolio"]
    return "죄송해요, 잘 못 알아들었어요. 종목 이름이나 '내 수익률', '미국 증시'처럼 말씀해 주세요.", []


# ---------- LLM ----------
_NOT_UNDERSTOOD = "못 알아들었"
NUM_BLOCKED = "조회한 값과 숫자가 맞지 않아서 답을 멈췄어요. 종목 이름과 함께 한 번 더 물어봐 주세요."


def tidy_llm(text: str, mode: Mode) -> str:
    """Claude 답을 규칙 답과 같은 모양으로: 마크다운 기호 제거, 퍼센트 소수 첫째 자리, 지수 소수점 제거, 쉽게 모드 용어."""
    t = re.sub(r"[*#`>]+|^\s*[-•]\s*", "", text, flags=re.M)
    # 범위(4.00~4.25%)의 끝 값은 줄이지 않음 (12/10: 연준 금리가 '4.00~4.2%'로 나옴)
    t = re.sub(r"(?<![~∼\d.])(\d+\.\d{2,})\s?%", lambda m: f"{float(m.group(1)):.1f}%", t)
    t = re.sub(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d{4,})\.\d{1,2}(?![\d%])", lambda m: f"{round(float(m.group(0).replace(',', ''))):,}", t)
    if mode == "easy":
        t = t.replace("보합이에요", "거의 그대로예요").replace("보합", "거의 그대로")
    return re.sub(r"\s+", " ", t).strip()
# Claude 답에서 투자 권유·주가 예측으로 들리는 표현 (나오면 그 답은 쓰지 않음)
_UNSAFE = re.compile(r"(사|파|매수하|매도하|담으|정리하)(세요|시길|는 게 좋)|추천(해|드려|합니다)|오를 (거|것)|내릴 (거|것)|떨어질 (거|것)|상승할 (거|것)|하락할 (거|것)|목표가는")


async def llm_answer(history: list, mode: Mode) -> tuple[str, list[str], bool]:
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    system = SYSTEM_PROMPT.format(mode_guide=MODE_GUIDE[mode])
    used: list[str] = []
    ended = False
    import logging as _lg
    import time as _t
    tlog = _lg.getLogger("kiba.timing")
    for _ in range(4):  # 도구 호출 최대 4번
        t0 = _t.monotonic()
        resp = await client.messages.create(
            model=settings.llm_model, max_tokens=700, system=system, tools=TOOLS, messages=history,
        )
        tlog.warning("llm %dms stop=%s", int((_t.monotonic() - t0) * 1000), resp.stop_reason)  # 응답 지연 분석 (12/9)
        history.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        if resp.stop_reason != "tool_use":
            text = " ".join(b.text for b in resp.content if b.type == "text").strip()
            if resp.stop_reason == "max_tokens":  # 길이 상한에 걸려 문장 중간에서 끊긴 답: 마지막 완결 문장까지만 (중간에 끊긴 문장을 읽지 않게)
                import logging
                logging.getLogger("kiba").warning("llm max_tokens cut %d자", len(text))
                m = re.search(r"^.*[.?!요다죠까](?=\s|$)", text, re.S)
                text = m.group(0) if m else text
            return text, used, ended
        # 한 번에 여러 도구를 부르면 동시에 조회 (12/9: 시세+보유 종목을 차례로 불러 7.8초 걸린 질문)
        calls = [b for b in resp.content if b.type == "tool_use"]
        for b in calls:
            used.append(b.name)
            ended = ended or b.name == "end_conversation"
        t1 = _t.monotonic()

        async def _one(b):
            try:
                return await run_tool(b.name, b.input or {})
            except Exception as e:
                return {"error": f"조회 실패 {type(e).__name__}"}
        outs = await asyncio.gather(*[_one(b) for b in calls])
        tlog.warning("tools %dms %s", int((_t.monotonic() - t1) * 1000), ",".join(b.name for b in calls)[:80])
        results = [{"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, ensure_ascii=False)} for b, out in zip(calls, outs)]
        history.append({"role": "user", "content": results})
    return "죄송해요, 답변을 만드는 데 시간이 걸리고 있어요. 다시 한 번 말씀해 주세요.", used, ended


async def _verify_numbers(answer: str, history: list, before: int, said: str, mode: Mode) -> str | None:
    """Claude 답의 숫자를 이번 질문에서 조회한 값과 맞춰 본다. 안 맞으면 한 번 고쳐 쓰게 하고, 그래도 안 맞으면 버린다."""
    from . import factcheck as fc

    fc.STATS["checked"] += 1
    src = fc.Sources.build(fc.tool_outputs_from(history[before:]), said)
    bad = fc.unverified(answer, src)
    if not bad:
        fc.STATS["passed"] += 1
        return answer
    import logging
    log = logging.getLogger("kiba")
    log.warning("factcheck: 조회값에 없는 숫자 %s", bad)
    if budget.take_llm():
        history.append({"role": "user", "content": f"[검증] 방금 답의 {', '.join(bad)}는 조회한 값에 없어요. 도구 결과에 있는 숫자만 써서 같은 질문에 다시 짧게 답해 주세요. 계산이 필요하면 하지 말고 조회값을 그대로 말해 주세요."})
        try:
            r3, _, _ = await llm_answer(history, mode)
        except Exception:
            r3 = ""
        r3 = tidy_llm(r3, mode) if r3 and not _UNSAFE.search(r3) else ""
        src = fc.Sources.build(fc.tool_outputs_from(history[before:]), said)
        if r3 and not fc.unverified(r3, src):
            fc.STATS["fixed_on_retry"] += 1
            return r3
    fc.STATS["blocked"] += 1
    log.warning("factcheck: 답을 버림")
    return None


_last: dict[str, str] = {}  # 사용자별 마지막 답 ("다시 말해 줘")


async def handle_chat(req: ChatRequest) -> ChatResponse:
    r = await _handle_chat(req)
    if r.reply and not r.end_conversation:
        _last[req.user_id] = r.reply
        if len(_last) > 500:
            _last.pop(next(iter(_last)))
    return r


def pick_text(raw: str) -> tuple[str, str | None]:
    """받아쓰기 보정을 쓸지 정하고 (문장, 종목 코드)를 돌려준다. 정확도 측정도 이 함수를 쓴다."""
    fixed = fix_transcript(raw)
    r_raw, r_fix = market.resolve_code(raw, fuzzy=False), (market.resolve_code(fixed) if fixed != raw else None)
    # 원문에 종목 정식 이름이 그대로 있으면 보정하지 않음 ("삼성전자 왜 올랐어"가 '삼성전자우'로 바뀌던 것)
    nm = market.name_of(r_raw) if r_raw else ""
    # 정식 이름(3자 이상)이 낱말 그대로 있을 때만: '서연'·'두산'처럼 짧거나 낱말 일부에 걸린 건 보정을 씀
    if r_raw and r_fix and r_fix != r_raw and len(nm) >= 3 and market.name_of(r_fix).replace(" ", "").startswith(nm.replace(" ", "")):
        return raw, r_raw  # '삼성 전자 왜' → '삼성전자우'처럼 뒤 낱말이 붙어 다른 종목이 된 보정은 버림
    exact = len(nm) >= 3 and bool(re.search(rf"(?<![가-힣A-Za-z0-9]){re.escape(nm)}(?![가-힣A-Za-z0-9])|(?<![가-힣A-Za-z0-9]){re.escape(nm)}(?=[은는이가을를도의]\b)", raw))
    # 원문이 짧은 엉뚱한 종목에 걸려도("한미 서연 스" → '서연') 보정 문장이 다른 종목을 가리키면 보정을 씀 (긴 이름 우선으로 맞췄기 때문)
    if fixed != raw and not exact and (not r_raw or (r_fix and r_fix != r_raw)):
        return fixed, r_fix
    return raw, r_raw


# 증권과 상관없는 질문 (날씨·맛집·노래 등): "저는 증권 비서라 몰라요"로 가볍게 넘김. 주식·경제 말이 같이 있으면 넘기지 않음
_OFF_TOPIC = re.compile(r"날씨|기온|비\s?(와|올|오나|온대)|눈\s?(와|올|오나)|미세\s?먼지|우산|맛집|점심\s?(뭐|메뉴)|저녁\s?(뭐|메뉴)|메뉴\s?추천|노래|음악|틀어\s?줘|영화|드라마|연예인|축구|야구|농구|경기\s?결과|운세|별자리|로또|번역|길\s?(찾|안내)|몇\s?시야|지금\s?몇\s?시")
_FIN_WORD = re.compile(r"주식|주가|종목|증시|코스피|코스닥|나스닥|환율|금리|수익|계좌|공시|배당|시장|경제|투자|브리핑|관련주|테마")
CHEER = re.compile(r"(몇\s?등|몇\s?위)\s?(이나|쯤|정도)?\s?(할|하겠|할까|될까|먹|예상|같아|것\s?같|거\s?같)")
CHEER_REPLY = "1등이요. 제가 옆에서 응원할게요."
GREET = re.compile(r"^(헤이\s*)?(키바야?|기바야?)?[\s,.!~]*(안녕|안녕하세요|안녕하십니까|안뇽|하이|헬로|반가워|반가워요|반갑습니다)[\s,.!?~]*(키바야?)?[\s,.!?~]*$")
GREET_REPLY = "안녕하세요, 김건 팀장님! 키바예요. 궁금한 거 편하게 물어보세요."
OFF_TOPIC_REPLY = "저는 증권 비서 키바라서 그런 정보는 잘 몰라요. 내 종목이나 시장 소식이라면 바로 알려 드릴게요."


async def _handle_chat(req: ChatRequest) -> ChatResponse:
    session_id = req.session_id or uuid.uuid4().hex
    _prune_sessions()
    mode = req.mode or storage.get_settings(req.user_id).mode
    raw = strip_wake(req.message) or req.message.strip()  # 앱이 못 뺀 '키바야'도 서버에서 한 번 더 뺌
    # 받아쓰기 보정: 원문에서 종목을 못 찾을 때만 비슷한 발음으로 맞춘다 ("삼천 몇 주" -> "삼전 몇 주")
    text, code_now = pick_text(raw)
    text = _FOMC_SPOKEN.sub("FOMC", text)  # 받아쓰기가 '에프오엠씨'로 적은 것 (12/11)
    heard = text if text != raw else None
    # 이어 묻기: "삼성전자 얼마야" 다음 "왜 올랐어"처럼 종목 없이 물으면 바로 앞 종목으로 이어서 답함
    if code_now:
        _ref[session_id] = market.name_of(code_now)
    elif session_id in _ref and len(text) <= 25 and _FOLLOW.search(text) and not _MARKET_WORD.search(text):
        text = f"{_ref[session_id]} {text}"

    # 빠른 처리: 종료·주문은 LLM을 거치지 않아 즉시 응답 (음성은 지연이 체감되기 쉬움)
    if re.search(r"다시\s?(말해|한\s?번|얘기|들려)|뭐라고(\s?했|요)?\??$|못\s?들었", text) and _last.get(req.user_id):
        return ChatResponse(session_id=session_id, reply=_last[req.user_id], end_conversation=False, tools_used=[], heard=heard)
    if _wants_end(text):
        _sessions.pop(session_id, None)
        return ChatResponse(session_id=session_id, reply=END_REPLY, end_conversation=True, tools_used=[], heard=heard)
    named = market.resolve_code(text, fuzzy=False) is not None  # 비슷한 발음 말고 이름이 그대로 있을 때만
    if GREET.match(raw.strip()) or GREET.match(text.strip()):  # 시연 첫 마디: '키바야, 안녕' → 심사위원 인사 (12/10 사용자). 말 전체가 인사일 때만
        return ChatResponse(session_id=session_id, reply=GREET_REPLY, end_conversation=False, tools_used=[], heard=heard)
    if not named and CHEER.search(text):  # 시연 한마디 (12/10 사용자): '우리 몇 등 할 것 같아?' → 1등이요. 종목 순위 질문은 제외
        return ChatResponse(session_id=session_id, reply=CHEER_REPLY, end_conversation=False, tools_used=[], heard=heard)
    if not named and _OFF_TOPIC.search(text) and not _FIN_WORD.search(text):  # 증권과 상관없는 질문: LLM 없이 가볍게 넘김 (12/10)
        return ChatResponse(session_id=session_id, reply=OFF_TOPIC_REPLY, end_conversation=False, tools_used=[], heard=heard)
    if _wants_order(text, named):
        # 앱이 주문 말을 놓치고 여기로 보낸 경우의 안전망: 종목을 알면 주문 화면을 열라는 view 만 돌려준다.
        # 주문은 넣지 않는다 (/v1/order 를 부르지 않음, 확인·비밀번호는 사람이 누름)
        oc = code_now or market.resolve_code(text)
        q = await market.quote(oc) if oc and not market_is_us(oc) else None
        if q and q.price:
            nm = q.name or market.name_of(oc)
            return ChatResponse(session_id=session_id, reply=f"{nm} 주문 화면을 열게요. 마지막 확인은 직접 눌러 주세요.",
                                end_conversation=False, tools_used=["order_screen"], heard=heard,
                                view={"kind": "order", "code": oc, "name": nm, "price": q.price, "change_rate": q.change_rate,
                                      "side": order_intent.side(text, named), "q": text})
        return ChatResponse(session_id=session_id, reply=ORDER_REPLY, end_conversation=False, tools_used=[], heard=heard)

    # 규칙 먼저: 규칙으로 답할 수 있으면 바로 답한다 (빠르고 비용 없고 문장이 검증돼 있음).
    # 규칙이 못 알아들은 질문만, 키가 있고 하루 상한이 남았을 때 Claude에게 보낸다.
    reply, used = await rule_based(text, mode)
    ended, by_llm = False, False
    if settings.llm_enabled and _NOT_UNDERSTOOD in reply and budget.take_llm():
        history = _sessions[session_id]
        before = len(history)
        history.append({"role": "user", "content": text})
        try:
            r2, u2, e2 = await llm_answer(history, mode)
            if r2 and not _UNSAFE.search(r2):
                r2 = tidy_llm(r2, mode)
                r2 = await _verify_numbers(r2, history, before, text, mode)
                if r2:
                    reply, used, ended, by_llm = r2, u2, e2, True
                else:  # 조회값과 맞지 않는 숫자가 남은 답: 읽지 않고, 왜 멈췄는지만 말함
                    reply, used = NUM_BLOCKED, u2
        except Exception:
            pass
        if not by_llm:
            del history[before:]  # 실패하거나 추천·예측처럼 들리는 답은 버리고 규칙 답을 씀
    if not by_llm:
        _sessions[session_id] = _sessions[session_id] + [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
    _sessions[session_id] = _trim(_sessions[session_id])

    if ended:
        _sessions.pop(session_id, None)
    reply = tone(reply, mode)
    return ChatResponse(session_id=session_id, reply=reply, end_conversation=ended, tools_used=used, heard=heard, view=await build_view(text, used))


def _trim(history: list) -> list:
    """최근 MAX_TURNS개의 '사용자 텍스트 질문'부터 남긴다 (도구 결과 중간에서 자르지 않도록)."""
    starts = [i for i, m in enumerate(history) if m["role"] == "user" and isinstance(m["content"], str)]
    if len(starts) <= MAX_TURNS:
        return history
    return history[starts[-MAX_TURNS]:]
