"""종목 인사이트: '왜 움직였나' + '예전에 비슷한 공시 뒤엔 어땠나'.

브리핑(이상 변동·공시 항목)과 대화("하이닉스 왜 올랐어?")가 같은 함수를 쓴다.
"""
import asyncio
from datetime import date

from .analysis import anomaly, cause, flow, precedent
from .services.market import market


_PLAIN = [  # 공시 이름 → 초등학생도 아는 말
    (("공급계약", "판매"), "큰 물건을 팔기로 계약했다는"),
    (("유상증자",), "주식을 새로 더 만들어 돈을 모은다는"),
    (("무상증자",), "주식을 공짜로 더 나눠 준다는"),
    (("자기주식", "자사주"), "자기 회사 주식을 사들인다는"),
    (("배당",), "주주에게 돈을 나눠 준다는"),
    (("실적", "영업"), "회사 성적표가 나왔다는"),
    (("합병", "인수", "취득"), "다른 회사를 사거나 합친다는"),
    (("소송",), "재판에 관한"),
    (("기업설명회", "IR"), "회사 설명회를 연다는"),
]


def plain_disclosure(title: str) -> str:
    for keys, words in _PLAIN:
        if any(k in title for k in keys):
            return words
    return "중요한"


async def move_reason(code: str, mode: str = "normal") -> dict:
    """반환: {"cause": 원인 종류, "text": 말할 문장(종목명 제외), "precedent": 과거 반응 요약 또는 None}"""
    today = date.today().strftime("%Y%m%d")
    q, hist, holdings, discs = await asyncio.gather(
        market.quote(code), market.history(code), market.holdings(), market.disclosures([code]))
    if not q:
        return {"cause": "none", "text": "", "precedent": None}
    news, flows = await asyncio.gather(market.news(code, q.name), market.investor_flow(code))
    a = anomaly.detect(hist, q.change_rate)
    peers = [h.change_rate for h in holdings if h.code != code]
    c = cause.explain(q.change_rate, a.z, [d for d in discs if d.code == code], news, peers)
    text = c.text + "."
    if mode == "easy":  # 쉽게: '공시'·공시 제목 대신 무슨 소식인지 풀어서
        if c.kind == "disclosure" and c.item:
            text = f"오늘 회사가 {plain_disclosure(c.item.title)} 발표를 했는데, 그 영향으로 보여요."
        elif c.kind == "market":
            text = "이 회사만의 일이라기보다, 오늘 주식시장 전체가 같이 움직였어요."
        elif c.kind == "normal":
            text = "평소에도 이 정도는 오르내려서, 특별한 이유는 없어 보여요."
    prec = None
    if c.kind == "disclosure" and c.item:
        prec = await market.precedent(code, c.item.title, today)
        if prec:
            ps = precedent.speech(prec, mode)
            text += " " + (ps.replace("공시", "발표") if mode == "easy" else ps)
    fl = flow.flow_speech(flows, easy=mode == "easy")
    if fl:  # 수급은 원인 단정이 아니라 사실로 덧붙인다
        text += " " + fl
    return {"cause": c.kind, "text": text, "precedent": prec.__dict__ if prec else None, "flow": fl,
            "change_rate": q.change_rate, "name": q.name, "z": round(a.z, 2)}


SCHED_FILTERS = [
    (("금통위", "금리결정", "금리발표", "금리"), ("RATE_DECISION", "RATE_MEETING")),
    (("소비자물가", "cpi"), ("CPI",)),
    (("생산자물가", "ppi"), ("PPI",)),
    (("물가",), ("CPI", "PPI")),
    (("gdp", "성장률", "국내총생산"), ("GDP",)),
    (("국민소득", "gni"), ("GNI",)),
    (("국제수지", "경상수지"), ("BOP",)),
]


async def upcoming(message: str = "", code: str | None = None, mode: str = "normal", limit: int = 2) -> dict:
    """다가오는 국내 경제 일정 + 내 종목 업종의 과거 반응 (팀 AIR DB). 대화·브리핑 공용.

    code가 있으면 그 종목 기준, 없으면 보유 종목 전체 기준. 메시지에 '금리', '물가' 같은 말이 있으면 그 일정만.
    """
    from .analysis.event_impact import event_speech, pick

    hs = await market.holdings()
    names = {h.code: h.name for h in hs}
    codes = [code] if code else list(names)
    if code and code not in names:
        q = await market.quote(code)
        names[code] = q.name if q else code
    events = await market.kr_schedule(codes) if codes else await market.kr_schedule([])
    t = message.replace(" ", "").lower()
    wanted = next((inds for keys, inds in SCHED_FILTERS if any(k in t for k in keys)), None)
    if wanted:
        events = [e for e in events if e["indicator"] in wanted]
    chosen: list[dict] = []
    if events:
        chosen.append(events[0])
        nxt = next((e for e in events[1:] if pick(e, codes)), None)  # 가장 가까운 일정 + 내 종목 근거가 있는 다음 일정
        if limit > 1 and nxt and not pick(events[0], codes):
            chosen.append(nxt)
    texts = [event_speech(e, names, mode, codes=codes, note=(i == len(chosen) - 1)) for i, e in enumerate(chosen)]
    return {"events": events, "chosen": chosen, "text": " ".join(texts), "names": names, "codes": codes}
