"""받아쓰기 후보 고르기: 일레븐랩스 결과와 아이폰 인식 후보(최대 3개) 중 키바가 알아듣는 문장을 고른다.

기본은 일레븐랩스(대체로 더 정확). 다만 일레븐랩스 문장에서 종목도 질문 말도 못 찾았는데
아이폰 후보에서는 종목이 정확히 잡히면 그 후보를 쓴다. 종목 사전(전 종목 이름·줄임말)으로 점수를 매긴다.
"""
from __future__ import annotations

import re

_INTENT = re.compile(r"얼마|어때|왜|뉴스|공시|수익|손익|계좌|잔고|브리핑|환율|코스피|코스닥|나스닥|일정|금리|차트|매수|매도|사\s?줘|팔아|그만|종료|다시")


def score(text: str) -> int:
    from .chat import pick_text
    from .services.market import market
    t = (text or "").strip()
    if not t:
        return -1
    s = 0
    _, code = pick_text(t)
    if code:
        s += 2
        if market.resolve_code(t, fuzzy=False):
            s += 1  # 보정 없이 바로 잡힌 종목
    if _INTENT.search(t):
        s += 1
    return s


def choose(eleven: str, apple: list[str]) -> tuple[str, str]:
    """(고른 문장, 어디서: eleven|apple0|apple1…)"""
    cands = [("eleven", eleven)] + [(f"apple{i}", a) for i, a in enumerate(apple[:3])]
    cands = [(k, (v or "").strip()) for k, v in cands if (v or "").strip()]
    if not cands:
        return "", ""
    best_k, best_v = cands[0]
    best_s = score(best_v)
    if best_k == "eleven" and best_s >= 2:
        return best_v, best_k  # 일레븐랩스가 종목을 잡았으면 그대로
    for k, v in cands[1:]:
        s = score(v)
        if s > best_s + 0:  # 더 알아듣는 후보만 (같으면 앞의 것)
            best_k, best_v, best_s = k, v, s
    return best_v, best_k
