"""쉽게(초등학생 수준) 설명에 쓰는 말 바꾸기. 공시 이름·등락률을 쉬운 말로 (예측·추천 문구 없음)."""
from __future__ import annotations

import re

from .speech import headline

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




def easy_move(rate: float) -> str:
    """퍼센트 대신 '조금/꽤/많이'."""
    if abs(rate) < 0.05:
        return "거의 그대로예요"
    size = "조금" if abs(rate) < 1 else "꽤" if abs(rate) < 3 else "많이"
    return f"{size} {'올랐어요' if rate > 0 else '내렸어요'}"


def plain_news(title: str, name: str = "") -> str:
    """뉴스 제목은 길고 어려우니 짧은 한 조각만. 종목 이름뿐인 조각은 건너뛰고, 어절 단위로 6어절까지."""
    key = name.replace(" ", "")
    for part in headline(title).split(","):
        p = part.strip()
        rest = p.replace(" ", "")
        if key and rest.startswith(key):
            p = p[len(name):].strip() if p.startswith(name) else p
        if len(p.split()) < 2 or re.search(r"[A-Za-z]{2,}", p):  # 쉽게: 영문 약어(HBM3E 등)가 든 조각은 건너뜀
            continue
        return " ".join(p.split()[:6])
    return ""

def easy_cause(kind: str, item_title: str | None, default: str, name: str = "") -> str:
    """'왜 움직였나'를 쉽게: 공시 이름 대신 무슨 발표인지, 용어 없이."""
    if kind == "disclosure" and item_title:
        return f"오늘 회사가 {plain_disclosure(item_title)} 발표를 했는데, 그 영향으로 보여요"
    if kind == "news" and item_title:
        short = plain_news(item_title, name)
        return f"관련해서 이런 뉴스가 있었어요. {short}" if short else "관련 뉴스가 나왔어요"
    if kind == "market":
        return "이 회사만의 일이라기보다, 오늘 주식시장 전체가 같이 움직였어요"
    if kind == "normal":
        return "평소에도 이 정도는 오르내려서, 특별한 이유는 없어 보여요"
    if kind == "unknown":
        return "평소보다 크게 움직였는데, 아직 확인된 발표나 뉴스는 없어요"
    return default
