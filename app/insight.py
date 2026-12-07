"""종목 인사이트: '왜 움직였나' + '예전에 비슷한 공시 뒤엔 어땠나'.

브리핑(이상 변동·공시 항목)과 대화("하이닉스 왜 올랐어?")가 같은 함수를 쓴다.
"""
import asyncio
from datetime import date

from .analysis import anomaly, cause, precedent
from .services.market import market


async def move_reason(code: str, mode: str = "normal") -> dict:
    """반환: {"cause": 원인 종류, "text": 말할 문장(종목명 제외), "precedent": 과거 반응 요약 또는 None}"""
    today = date.today().strftime("%Y%m%d")
    q, hist, holdings, discs = await asyncio.gather(
        market.quote(code), market.history(code), market.holdings(), market.disclosures([code]))
    if not q:
        return {"cause": "none", "text": "", "precedent": None}
    news = await market.news(code, q.name)
    a = anomaly.detect(hist, q.change_rate)
    peers = [h.change_rate for h in holdings if h.code != code]
    c = cause.explain(q.change_rate, a.z, [d for d in discs if d.code == code], news, peers)
    text = c.text + "."
    prec = None
    if c.kind == "disclosure" and c.item:
        prec = await market.precedent(code, c.item.title, today)
        if prec:
            text += " " + precedent.speech(prec, mode)
    return {"cause": c.kind, "text": text, "precedent": prec.__dict__ if prec else None,
            "change_rate": q.change_rate, "name": q.name, "z": round(a.z, 2)}
