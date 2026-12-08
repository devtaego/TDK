"""양방향 음성 대화.

iOS 앱이 음성 인식(STT)으로 받은 문장을 보내면, 필요한 데이터를 조회해 짧은 답변을 돌려준다.
- LLM 키가 있으면: Claude가 도구(tool)를 골라 조회하고 답변 생성
- 없으면: 키워드 규칙으로 동작 (시연·오프라인용)
음성 주문·자동매매는 기획상 제외 범위라 요청이 와도 실행하지 않는다.
"""
import json
import re
import uuid
from collections import defaultdict

from .plain import easy_move
from .view import build_view
from . import storage
from .analysis import flow
from .briefing import _when, build_briefing, josa, josa_ro, macro_speech
from .config import settings
from .schemas import ChatRequest, ChatResponse, Mode
from .services.market import is_us as market_is_us, market
from .speech import gain, headline, krw, krw_approx, move, pct, price_text, signed_krw
from .stt_fix import fix_transcript, strip_wake
from . import budget
from .insight import move_reason, upcoming
from .analysis.event_impact import base_rate_speech

END_WORDS = ["그만", "종료", "끝내", "끝낼", "됐어", "고마워", "고맙", "수고", "잘자", "바이바이"]  # "바이"는 "바이오"와 겹쳐서 제외
QTY_RE = re.compile(r"몇\s?주|몇\s?개|수량|보유량|얼마나\s?(갖|가지|들고|샀)|주\s?(갖고|가지고|들고)\s?있|(갖고|가지고|들고)\s?있는|[가-힣](?<!거래)(?<!물)(?<!판매)(?<!생산)량(\s|$|[?.!])|(^|\s)양(\s|$|[?.!])")
# 수익률 '분석' 질문: 종목별 수익률, 비중, 제일 손해·이익 본 종목 (띄어쓰기 뺀 문장에서 찾음)
PF_RE = re.compile(r"종목별|각각|하나씩|비중|쏠|분석|(제일|가장|젤|어떤|어느|뭐가|최고|최악|많이).{0,8}(손해|손실|잃|이익|수익|벌|나쁜|좋은|잘된|못된|오른|떨어진|많이가진|많이산|많이들고|크게)|(손해|손실|이익|수익).{0,4}(제일|가장|큰|많은)|많이(가진|갖고|가지고|들고)")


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
    if re.search(r"손해|손실|잃|나쁜|못된|떨어진|최악", t) and not re.search(r"종목별|각각|하나씩|분석", t):
        w = by_pr[0]
        if w.profit_rate >= 0:
            return "지금 손실인 종목은 없어요. " + f"수익률이 제일 낮은 건 {one(w)}이에요."
        if mode == "easy":
            return f"처음 샀을 때보다 가장 많이 줄어든 건 {w.name}예요. {gain(_pnl(w))}."
        return f"산 가격 대비 가장 손해인 종목은 {josa_ro(w.name)}, {pct(w.profit_rate)} 손실이에요. 금액으로는 {krw_approx(abs(_pnl(w)))} 줄었어요."
    if re.search(r"이익|수익|벌|좋은|잘된|오른|최고", t) and re.search(r"제일|가장|젤|어떤|어느|뭐가|최고|많이", t) and not re.search(r"종목별|각각|하나씩|분석", t):
        b = by_pr[-1]
        if b.profit_rate <= 0:
            return "지금 수익인 종목은 없어요. " + f"손실이 제일 적은 건 {one(b)}이에요."
        if mode == "easy":
            return f"처음 샀을 때보다 가장 많이 늘어난 건 {b.name}예요. {gain(_pnl(b))}."
        return f"산 가격 대비 가장 수익이 큰 종목은 {josa_ro(b.name)}, {pct(b.profit_rate)} 수익이에요. 금액으로는 {krw_approx(_pnl(b))} 늘었어요."
    rows = sorted(hs, key=lambda h: abs(_pnl(h)), reverse=True)[:5]
    cost = sum(h.value - _pnl(h) for h in hs)
    tot = (total / cost - 1) * 100 if cost else 0.0
    if mode == "easy":
        return "하나씩 알려 드릴게요. " + ". ".join(one(h) for h in rows) + f". 모두 합치면 처음 샀을 때보다 {gain(total - cost)}."
    return f"종목별로 알려드릴게요. " + ". ".join(one(h) for h in rows) + f". 전체로는 {pct(tot)} {'수익' if tot >= 0 else '손실'}이에요."


LIST_RE = re.compile(r"뭐\s?(갖고|가지고|들고)\s?있|보유\s?(종목|목록)|어떤\s?종목\s?(갖|가지|있)")
ORDER_WORDS = ["사줘", "팔아", "매수해", "매도해", "주문해", "사 줘", "팔아줘", "구매해"]
MAX_TURNS = 10

_sessions: dict[str, list] = defaultdict(list)  # 세션별 대화 기록 (메모리. 운영 시 Redis 등으로)
_SESSIONS_MAX = 200  # 오래된 대화 세션부터 지움 (서버 메모리가 끝없이 늘지 않게, 대화 원문을 오래 들고 있지 않게)


def _prune_sessions() -> None:
    while len(_sessions) > _SESSIONS_MAX:
        _sessions.pop(next(iter(_sessions)))

MODE_GUIDE = {
    "easy": "투자 초보에게 말하듯 전문 용어를 풀어서 설명한다.",
    "normal": "일반 투자자 눈높이로 핵심 숫자와 함께 설명한다.",
    "investor": "숙련 투자자에게 말하듯 군더더기 없이 숫자 위주로 말한다.",
}

SYSTEM_PROMPT = """너는 키움증권 영웅문 안의 음성 투자 비서 '키바'다. 키움의 '키'와 카피바라의 '바'에서 따온 이름이다.
사용자는 운동, 출근 준비, 이동 중이라 화면을 보지 않고 이어폰이나 애플워치로 듣는다.

규칙:
- 한국어로, 귀로 듣기 좋게 2~3문장 이내로 답한다. 목록·표·이모지·마크다운 금지.
- 숫자는 '21만 2천 원', '6.8% 올랐어요'처럼 읽기 쉽게 말한다.
- 데이터는 반드시 도구로 조회해서 답한다. 모르는 건 추측하지 말고 모른다고 한다.
- 특정 종목을 사라/팔라는 추천이나 주가 예측은 하지 않는다. 정보와 사실만 전달한다.
- "왜 올랐어/내렸어"는 get_move_reason으로 근거를 확인하고, 원인은 "~로 보여요"처럼 단정하지 않는다. 과거 공시 반응은 지나간 기록일 뿐 앞으로를 뜻하지 않는다고 덧붙인다.
- 경제 일정의 업종 반응은 status가 ready인 것만 숫자로 말하고, 지난 기록이지 이번 예측이 아니라고 덧붙인다.
- 매수·매도 주문, 자동매매는 지원하지 않는다. 요청 시 영웅문 앱에서 직접 해달라고 안내한다.
- 사용자가 대화를 끝내려 하면 end_conversation 도구를 호출하고 짧게 인사한다.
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
    {"name": "get_kr_market", "description": "코스피·코스닥 지수 현재값과 오늘 등락률, 원·달러 환율(전 영업일 기준)을 조회한다.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_schedule", "description": "다가오는 국내(한국은행 금리 결정, 물가 발표 등)·미국 경제 일정과, 각 일정에 내 종목이 속한 업종이 과거 발표 다음 날 평소보다 몇 배 움직였는지(reaction, 표본 samples, 별점 stars, status가 ready일 때만 근거 충분), 현재 기준금리를 조회한다. stock을 주면 그 종목 기준.",
     "input_schema": {"type": "object", "properties": {"stock": {"type": "string", "description": "선택. 종목명"}}}},
    {"name": "end_conversation", "description": "사용자가 대화를 끝내려 할 때 호출한다.",
     "input_schema": {"type": "object", "properties": {}}},
]


# ---------- 도구 실행 ----------
async def run_tool(name: str, args: dict) -> dict:
    if name == "get_portfolio":
        hs = await market.holdings()
        return {"holdings": [
            {"name": h.name, "qty": h.qty, "price": h.price, "change_rate_today": h.change_rate,
             "value": round(h.value), "profit_rate": round(h.profit_rate, 2)} for h in hs
        ], "total_value": round(sum(h.value for h in hs))}
    if name in ("get_quote", "get_news", "get_disclosures"):
        code = market.resolve_code(args.get("stock", ""))
        if not code:
            return {"error": f"'{args.get('stock')}' 종목을 찾지 못했어요."}
        q = await market.quote(code)
        if name == "get_quote":
            return q.model_dump() if q else {"error": "시세를 가져오지 못했어요."}
        if name == "get_news":
            items = await market.news(code, q.name if q else code)
            return {"stock": q.name if q else code, "news": [i.title for i in items[:3]]}
        items = await market.disclosures([code])
        return {"stock": q.name if q else code, "disclosures": [i.title for i in items[:3]]}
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
    if name == "get_kr_market":
        fx = await market.fx()
        return {"indices": [i.model_dump() for i in await market.kr_indices()],
                "usdkrw": fx.model_dump() if fx else None, "note": "환율은 전 영업일 기준"}
    if name == "get_schedule":
        code = market.resolve_code(args.get("stock", "")) if args.get("stock") else None
        kr = await upcoming(args.get("stock", ""), code)
        br = await market.base_rate()
        return {"korea": [{**e, "date": e["date"].isoformat(),
                           "impacts": [{**i, "name": kr["names"].get(i["code"], i["code"])} for i in e["impacts"]]}
                          for e in kr["events"][:4]],
                "suggested_speech": kr["text"],
                "us": [e.model_dump() for e in await market.schedule()],
                "base_rate": ({**br, "asof": str(br["asof"]), "since": str(br["since"])} if br else None)}
    if name == "end_conversation":
        return {"ok": True}
    return {"error": "알 수 없는 도구"}


# 짧게 거절만 하는 말 ("더 궁금한 거 있으세요?"에 "없어요·아니요·괜찮아"): 문장 전체가 이것뿐일 때만 끝냄
_END_SOFT = re.compile(r"^(이제)?(끝|끝이야|아니|아니요|아뇨|아니오|없어|없어요|없음|없습니다|괜찮아|괜찮아요|괜찮습니다|딱히|딱히없어요?|아니없어요?|아니요없어요|아니괜찮아요?|다음에|나중에)$")


def _wants_end(text: str) -> bool:
    t = re.sub(r"[\s,.!?~]", "", text)
    return (any(w in t for w in END_WORDS) and len(t) <= 15) or bool(_END_SOFT.match(t))


def _wants_order(text: str) -> bool:
    return any(w in text for w in ORDER_WORDS)


ORDER_REPLY = "음성 주문은 아직 지원하지 않아요. 주문은 영웅문 앱에서 직접 해 주세요. 시세나 뉴스는 바로 알려드릴 수 있어요."
END_REPLY = "네, 대화를 마칠게요. 언제든 다시 불러 주세요."


# ---------- 규칙 기반 (LLM 없을 때) ----------
# "사도 돼?", "팔까?" 같은 매매 판단 질문: 추천·예측은 하지 않고 정보만 (주문 요청 '사줘'는 주문 화면 흐름이 따로 처리)
_ADVICE = re.compile(r"(사도\s?(돼|되|될까)|살까|사야\s?(돼|할까|하나)|팔까|팔아야|팔아도\s?(돼|될까)|매수해도|매도해도|들어가도\s?(돼|될까)|추천해|오를까|내릴까|떨어질까|전망|어떻게\s?될까|가도\s?(돼|될까)|괜찮을까)")
ADVICE_LINE = "사고팔지는 직접 판단하셔야 해요. 대신 지금 정보를 알려 드릴게요."


async def rule_based(message: str, mode: Mode) -> tuple[str, list[str]]:
    if _ADVICE.search(message):
        rest = _ADVICE.sub("어때", message)
        r, tools = await rule_based(rest, mode) if rest != message else ("", [])
        if not r or "못 알아들었" in r:
            return "사고팔지는 직접 판단하셔야 해요. 궁금한 종목 이름을 말씀해 주시면 시세와 오늘 소식을 알려 드릴게요.", tools
        return f"{ADVICE_LINE} {r}", tools
    t = message.replace(" ", "")
    code = market.resolve_code(message)

    if "브리핑" in t and not code and not any(k in t for k in ["언제", "몇시", "설정", "바꿔", "그만", "멈춰", "끝"]):
        b = await build_briefing("demo", mark=False)
        return (b.script or "지금은 전해 드릴 새 소식이 없어요."), ["get_briefing"]

    if code and market_is_us(code) and not any(k in t for k in ["수익", "손익", "몇주", "갖고", "보유"]):  # 테슬라·엔비디아 등 개별 미국 종목은 지수 질문보다 먼저
        q = await market.quote(code)
        if not q:
            return "미국 종목 시세를 가져오지 못했어요.", ["get_quote"]
        return f"{josa(q.name, '은는')} 지금 {price_text(q.price, q.currency)}, 오늘 {move(q.change_rate)}.", ["get_quote"]
    if any(k in t for k in ["환율", "달러", "원달러", "원화"]) and not code:
        fx = await market.fx()
        if not fx:
            return "환율 데이터는 아직 연결되어 있지 않아요.", ["get_fx"]
        return f"원·달러 환율은 전 영업일 기준 1달러에 {fx.value:,.1f}원이고, {move(fx.change_rate)}.", ["get_fx"]
    if any(k in t for k in ["코스피", "코스닥", "국내증시", "국내시장", "우리나라증시", "한국증시", "지수"]) and not any(k in t for k in ["미국", "나스닥", "해외"]):
        idx = await market.kr_indices()
        want = [i for i in idx if i.name in t] or idx
        if not want:
            return "코스피·코스닥 지수를 가져오지 못했어요.", ["get_kr_market"]
        return " ".join(f"{josa(i.name, '은는')} {i.value:,.2f}, 오늘 {move(i.change_rate)}." for i in want), ["get_kr_market"]
    if not (code and not market_is_us(code)) and (any(k in t for k in ["미국", "나스닥", "해외", "뉴욕", "s&p"]) or re.search(r"다우(?!기술|데이타|데이터)", t)):  # '다우기술'은 국내 종목
        idx = await market.overseas()
        if not idx:
            return "미국 증시 데이터는 아직 연결되어 있지 않아요.", ["get_overseas_market"]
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
        kr = await upcoming(message, code, mode)
        if kr["text"]:
            return kr["text"], ["get_schedule"]
        ev = await market.schedule()
        if not ev:
            return "다가오는 경제 일정 데이터는 아직 연결되어 있지 않아요.", ["get_schedule"]
        return " ".join(f"{_when(e.date)} {e.title} 일정이 있어요." for e in ev[:2]), ["get_schedule"]
    if code and any(k in t for k in ["수급", "외국인", "기관", "개인", "누가사", "누가팔"]):
        q = await market.quote(code)
        name = q.name if q else code
        fl = flow.flow_speech(await market.investor_flow(code), easy=mode == "easy")
        if not fl:
            return f"{name} 투자자별 매매 정보는 아직 가져오지 못했어요.", ["get_investor_flow"]
        return f"{name} 매매 동향이에요. {fl}", ["get_investor_flow"]
    if code and any(k in t for k in ["왜", "이유", "원인", "예전", "과거", "비슷한"]):
        r = await move_reason(code, mode)
        if not r["text"]:
            return "시세를 가져오지 못했어요.", ["get_move_reason"]
        return f"{josa(r['name'], '은는')} 오늘 {easy_move(r['change_rate']) if mode == 'easy' else move(r['change_rate'])}. {r['text']}", ["get_move_reason"]
    if code and "공시" in t:
        q = await market.quote(code)
        d = await market.disclosures([code])
        name = q.name if q else code
        if not d:
            return f"{name}의 최근 공시는 없어요.", ["get_disclosures"]
        return f"{name} 최근 공시는 {d[0].title.replace('ㆍ', ' ')}이에요.", ["get_disclosures"]
    if code and any(k in t for k in ["뉴스", "소식", "이슈"]):
        q = await market.quote(code)
        n = await market.news(code, q.name if q else code)
        name = q.name if q else code
        if not n:
            return f"{name} 관련 새 소식은 아직 없어요.", ["get_news"]
        return f"{name} 최신 소식이에요. {headline(n[0].title)}.", ["get_news"]
    if not code and any(k in t for k in ["뉴스", "소식", "이슈"]) and any(k in t for k in ["내", "보유", "갖고", "종목"]):
        hs = await market.holdings()
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_news"]
        items = await market.news_for([(h.code, h.name) for h in hs[:5]])
        if not items:
            return "갖고 계신 종목의 새 소식은 아직 없어요.", ["get_news"]
        names = {h.code: h.name for h in hs}
        return "내 종목 소식이에요. " + " ".join(f"{names.get(i.code, '')}, {headline(i.title)}." for i in items[:3]), ["get_news"]
    if not code and PF_RE.search(t):
        hs = await market.holdings()
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
        return portfolio_detail(t, hs, mode), ["get_portfolio"]
    if QTY_RE.search(message) and not any(k in t for k in ["수익", "손익", "벌", "잃"]) or (not code and LIST_RE.search(message)):
        hs = await market.holdings()
        if not code:
            if not hs:
                return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
            return "지금 갖고 계신 건 " + ", ".join(f"{h.name} {h.qty}주" for h in hs) + "예요.", ["get_portfolio"]
        h = next((x for x in hs if x.code == code), None)
        if not h:
            q = await market.quote(code)
            return f"{josa(q.name if q else code, '은는')} 갖고 계신 주식이 없어요.", ["get_portfolio"]
        if mode == "investor":
            return f"{h.name} {h.qty}주, 평균 {krw(h.avg_price)}, 평가금액 {krw_approx(h.value)}.", ["get_portfolio"]
        tail = f"지금 가격으로 {krw_approx(h.value)}어치예요." if mode == "easy" else f"평균 {krw(h.avg_price)}에 사셨고, 평가금액은 {krw_approx(h.value)}이에요."
        return f"{josa(h.name, '은는')} {h.qty}주 갖고 계세요. {tail}", ["get_portfolio"]
    if code:
        q = await market.quote(code)
        if not q:
            return "시세를 가져오지 못했어요.", ["get_quote"]
        hs = {h.code: h for h in await market.holdings()}
        h = hs.get(code)
        if mode == "easy":  # 쉽게(초등학생 수준): 퍼센트·용어 없이, 숫자는 둘까지
            msg = f"{q.name} 한 주는 지금 {price_text(q.price, q.currency)}이에요. 어제보다 {easy_move(q.change_rate)}."
            if h:
                msg += f" 갖고 계신 걸 다 합치면 처음 샀을 때보다 {gain(_pnl(h))}."
        elif mode == "investor":  # (화면에서는 안 씀) 숫자 위주
            msg = f"{q.name} {price_text(q.price, q.currency)}, 전일 대비 {move(q.change_rate, False)}."
            if h:
                msg += f" 보유 {h.qty}주, 평균 단가 {krw(h.avg_price)}, 수익률 {pct(h.profit_rate)} {'수익' if h.profit_rate >= 0 else '손실'}, 평가손익 {signed_krw(_pnl(h))}."
        else:  # 자세히: 자연스러운 문장에 퍼센트·평균 단가·내 돈
            msg = f"{josa(q.name, '은는')} 지금 {price_text(q.price, q.currency)}이에요. 어제보다 {move(q.change_rate)}."
            if h:
                msg += f" 갖고 계신 {h.qty}주는 평균 {krw(h.avg_price)}에 사셨고, 수익률은 {'플러스' if h.profit_rate >= 0 else '마이너스'} {pct(h.profit_rate)}, {gain(_pnl(h))}."
        return msg, ["get_quote"]
    if any(k in t for k in ["수익", "잔고", "보유", "내주식", "내종목", "자산", "계좌", "포트폴리오", "움직인"]):
        hs = await market.holdings()
        if not hs:
            return "보유 종목을 아직 불러오지 못했어요.", ["get_portfolio"]
        total = sum(h.value for h in hs)
        day = sum(h.value - h.value / (1 + h.change_rate / 100) for h in hs)
        cost = sum(h.value / (1 + h.profit_rate / 100) for h in hs if h.profit_rate > -100)
        pr = (total / cost - 1) * 100 if cost else 0.0
        best = max(hs, key=lambda h: h.change_rate)
        worst = min(hs, key=lambda h: h.change_rate)
        whole = f"산 가격 대비 {pct(pr)} {'수익' if pr >= 0 else '손실'}이에요" if abs(pr) >= 0.05 else "산 가격과 거의 같아요"
        if best.change_rate > 0:
            pick = f"가장 많이 오른 종목은 {josa_ro(best.name)}, {move(best.change_rate)}."
        else:
            pick = f"오늘은 오른 종목이 없고, {josa(worst.name, '이가')} {move(worst.change_rate)}."
        if mode == "easy":  # 쉽게: 용어 없이, 숫자는 둘까지
            top = f"오늘은 {josa(best.name, '이가')} 가장 많이 올랐어요." if best.change_rate > 0 else f"오늘은 {josa(worst.name, '이가')} 가장 많이 내렸어요."
            msg = f"가진 주식을 지금 다 합치면 {krw_approx(total)}이에요. 처음 샀을 때보다 {gain(total - cost)}. {top}"
        elif mode == "investor":  # (화면에서는 안 씀) 숫자 위주
            msg = (f"평가금액 {krw_approx(total)}, 누적 수익률 {pct(pr)} {'수익' if pr >= 0 else '손실'}, 평가손익 {signed_krw(total - cost)}. "
                   f"당일 손익 {signed_krw(day)}. 최대 상승 {best.name} {move(best.change_rate, False)}, 최대 하락 {worst.name} {move(worst.change_rate, False)}.")
        else:  # 자세히: 쉬운 문장에 퍼센트와 내 돈
            msg = f"지금 계좌는 {krw_approx(total)}이에요. 산 값보다 {pct(pr)}, {gain(total - cost)}. 오늘 하루로는 {gain(day)}. {pick}"
        return msg, ["get_portfolio"]
    return "죄송해요, 잘 못 알아들었어요. 종목 이름이나 '내 수익률', '미국 증시'처럼 말씀해 주세요.", []


# ---------- LLM ----------
async def llm_answer(history: list, mode: Mode) -> tuple[str, list[str], bool]:
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    system = SYSTEM_PROMPT.format(mode_guide=MODE_GUIDE[mode])
    used: list[str] = []
    ended = False
    for _ in range(4):  # 도구 호출 최대 4번
        resp = await client.messages.create(
            model=settings.llm_model, max_tokens=400, system=system, tools=TOOLS, messages=history,
        )
        history.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        if resp.stop_reason != "tool_use":
            text = " ".join(b.text for b in resp.content if b.type == "text").strip()
            return text, used, ended
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                used.append(b.name)
                ended = ended or b.name == "end_conversation"
                out = await run_tool(b.name, b.input or {})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, ensure_ascii=False)})
        history.append({"role": "user", "content": results})
    return "죄송해요, 답변을 만드는 데 시간이 걸리고 있어요. 다시 한 번 말씀해 주세요.", used, ended


_PRICE_Q = re.compile(r"^(.{1,20}?)\s*(주가|가격|시세|현재가)?\s*(얼마|얼마야|얼마예요|얼마에요|얼마지|얼마니|어때|어때요|알려\s?줘|알려\s?주세요)?[\s?.!]*$")


_MKT_Q = re.compile(r"^(오늘\s?)?(지금\s?)?(코스피|코스닥|코스피\s?코스닥|코스피랑\s?코스닥|환율|원\s?달러\s?환율|달러\s?환율|국내\s?증시)\s?(는|은|이|가)?\s?(얼마|얼마야|어때|어때요|어땠어|알려\s?줘)?[\s?.!]*$")


def _simple_price(text: str) -> bool:
    """종목 하나 + '얼마/가격/시세'만 있는 짧은 질문. '왜·뉴스·공시·내·수익' 같은 말이 있으면 LLM이 답함."""
    t = text.strip()
    if len(t) > 24 or re.search(r"왜|뉴스|공시|내 |내가|수익|비교|랑|하고|보다|살까|팔까|사야|팔아|사 줘|사줘|주문|매수|매도|전망|예측|추천", t):
        return False
    if not re.search(r"얼마|가격|시세|현재가|주가", t):
        return False
    return bool(market.resolve_code(t)) and bool(_PRICE_Q.match(t))


def _simple_market(text: str) -> bool:
    """"코스피 어때", "환율 얼마야"처럼 지수·환율만 묻는 짧은 질문."""
    return bool(_MKT_Q.match(text.strip()))


async def handle_chat(req: ChatRequest) -> ChatResponse:
    session_id = req.session_id or uuid.uuid4().hex
    _prune_sessions()
    mode = storage.get_settings(req.user_id).mode
    raw = strip_wake(req.message) or req.message.strip()  # 앱이 못 뺀 '키바야'도 서버에서 한 번 더 뺌
    # 받아쓰기 보정: 원문에서 종목을 못 찾을 때만 비슷한 발음으로 맞춘다 ("삼천 몇 주" -> "삼전 몇 주")
    fixed = fix_transcript(raw)
    # 원문이 짧은 엉뚱한 종목에 걸려도("한미 서연 스" → '서연') 보정 문장이 다른 종목을 가리키면 보정을 씀 (긴 이름 우선으로 맞췄기 때문)
    r_raw, r_fix = market.resolve_code(raw), (market.resolve_code(fixed) if fixed != raw else None)
    text = fixed if fixed != raw and (not r_raw or (r_fix and r_fix != r_raw)) else raw
    heard = text if text != raw else None

    # 빠른 처리: 종료·주문은 LLM을 거치지 않아 즉시 응답 (음성은 지연이 체감되기 쉬움)
    if _wants_end(text):
        _sessions.pop(session_id, None)
        return ChatResponse(session_id=session_id, reply=END_REPLY, end_conversation=True, tools_used=[], heard=heard)
    if _wants_order(text):
        return ChatResponse(session_id=session_id, reply=ORDER_REPLY, end_conversation=False, tools_used=[], heard=heard)

    # 단순 시세 질문("삼성전자 얼마야")이나 하루 LLM 상한을 넘은 경우는 규칙 기반으로 바로 답함 (빠르고 비용 없음)
    use_llm = settings.llm_enabled and not _simple_price(text) and not _simple_market(text) and budget.take_llm()
    if settings.llm_enabled and not use_llm:
        reply, used = await rule_based(text, mode)
        _sessions[session_id] = _trim(_sessions[session_id] + [{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
        return ChatResponse(session_id=session_id, reply=reply, end_conversation=False, tools_used=used, heard=heard, view=await build_view(text, used))

    if use_llm:
        history = _sessions[session_id]
        before = len(history)
        history.append({"role": "user", "content": text})
        try:
            reply, used, ended = await llm_answer(history, mode)
        except Exception:
            del history[before:]  # 실패한 턴은 기록에서 빼고 규칙 기반으로 대체
            reply, used = await rule_based(text, mode)
            ended = False
        _sessions[session_id] = _trim(history)
    else:
        reply, used = await rule_based(text, mode)
        ended = False

    if ended:
        _sessions.pop(session_id, None)
    return ChatResponse(session_id=session_id, reply=reply, end_conversation=ended, tools_used=used, heard=heard, view=await build_view(text, used))


def _trim(history: list) -> list:
    """최근 MAX_TURNS개의 '사용자 텍스트 질문'부터 남긴다 (도구 결과 중간에서 자르지 않도록)."""
    starts = [i for i, m in enumerate(history) if m["role"] == "user" and isinstance(m["content"], str)]
    if len(starts) <= MAX_TURNS:
        return history
    return history[starts[-MAX_TURNS]:]
