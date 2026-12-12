"""종목 인사이트: '왜 움직였나' + '예전에 비슷한 공시 뒤엔 어땠나'.

브리핑(이상 변동·공시 항목)과 대화("하이닉스 왜 올랐어?")가 같은 함수를 쓴다.
"""
import asyncio
from datetime import date

from .analysis import anomaly, cause, flow, precedent
from .services.market import market


from .plain import easy_cause  # noqa: E402


async def move_reason(code: str, mode: str = "normal") -> dict:
    """반환: {"cause": 원인 종류, "text": 말할 문장(종목명 제외), "precedent": 과거 반응 요약 또는 None}"""
    today = date.today().strftime("%Y%m%d")
    async def _soon(coro, default):  # 수급·과거 종가는 덧붙이는 정보라 늦으면(키움 대기) 기다리지 않음: '왜 움직였나' 답이 5~10초 걸리던 원인
        try:
            return await asyncio.wait_for(coro, 2.5)
        except Exception:
            return default
    # 시세·과거 종가·잔고·공시·뉴스·수급을 한 번에 (전에는 두 번에 나눠 기다렸음)
    q, hist, holdings, discs, news, flows = await asyncio.gather(
        market.quote(code), _soon(market.history(code), []), market.holdings(stale_ok=30), market.disclosures([code]),
        market.news(code, market.name_of(code)), _soon(market.investor_flow(code), []))
    if not q:
        return {"cause": "none", "text": "", "precedent": None}
    # 브리핑·알림과 같은 이상 변동 기준 (데이터팀 판정 > 팀 β·평소 변동폭 > 지수 차감 > 20일 변동폭). 늦으면 20일 변동폭으로
    from .briefing import find_anomalies
    t = (await _soon(find_anomalies([(code, q.change_rate)], [hist]), {})).get(code)
    if isinstance(t, dict):
        z = t.get("z_score") or 0.0
    else:
        a = t or await _soon(market.local_anomaly(code, q.change_rate, hist), None) or anomaly.detect(hist, q.change_rate)
        z = a.z
    peers = [h.change_rate for h in holdings if h.code != code]
    c = cause.explain(q.change_rate, z, [d for d in discs if d.code == code], news, peers)
    text = c.text + "."
    if mode == "easy":  # 쉽게: '공시'·공시 제목 대신 무슨 소식인지 풀어서
        text = easy_cause(c.kind, c.item.title if c.item else None, c.text, q.name) + "."
    prec = None
    if c.kind == "disclosure" and c.item:
        prec = await market.precedent(code, c.item.title, today)
        if prec:
            ps = precedent.speech(prec, mode)
            text += " " + ps
    fl = flow.flow_speech(flows, easy=mode == "easy")
    if fl:  # 수급은 원인 단정이 아니라 사실로 덧붙인다
        text += " " + fl
    return {"cause": c.kind, "text": text, "precedent": prec.__dict__ if prec else None, "flow": fl,
            "change_rate": q.change_rate, "name": q.name, "z": round(z, 2)}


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

    hs = await market.holdings(stale_ok=30)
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
