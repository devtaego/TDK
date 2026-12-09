"""쉽게(전문 용어 없이 일상적인 말로) 설명에 쓰는 말 바꾸기. 공시 이름·등락률을 쉬운 말로 (예측·추천 문구 없음)."""
from __future__ import annotations

import re

from .speech import headline

_PLAIN = [  # 공시 이름 → 누구나 바로 아는 일상적인 말
    (("생산중단", "영업정지"), "공장이나 일을 잠시 멈춘다는"),
    (("조회공시", "풍문"), "소문이나 기사에 대해 회사가 답했다는"),
    (("소유상황보고",), "임원이나 큰 주주가 주식을 사고팔았다는"),
    (("대량보유",), "큰 주주의 주식 수가 바뀌었다는"),
    (("최대주주변경",), "회사의 가장 큰 주인이 바뀐다는"),
    (("전환사채", "신주인수권"), "나중에 주식으로 바꿀 수 있는 빚을 낸다는"),
    (("분기보고서", "반기보고서", "사업보고서"), "회사 성적표를 냈다는"),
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


# 자세히 모드에서 읽는 공시 이름: 서식 제목을 귀로 알아듣는 말로 (뜻은 그대로)
_SPOKEN = [
    (r"조회공시.*(풍문|보도).*미확정", "소문이나 보도에 대한 회사 답변, 아직 정해진 건 없다는 내용"),
    (r"조회공시.*(풍문|보도).*(부인)", "소문이나 보도가 사실이 아니라는 회사 답변"),
    (r"조회공시.*(풍문|보도)", "소문이나 보도에 대한 회사 답변"),
    (r"조회공시", "거래소 질문에 대한 회사 답변"),
    (r"임원.*주요주주.*소유상황보고", "임원·주요주주의 주식 보유 변동 보고"),
    (r"대량보유상황보고", "5% 이상 큰 주주의 지분 변동 보고"),
    (r"단일판매.*공급계약", "공급 계약 체결"),
    (r"현금.*배당", "현금 배당 결정"),
    (r"자기주식.*처분", "자사주 처분 결정"),
    (r"자기주식.*취득.*신탁", "자사주 매입 신탁 계약"),
    (r"자기주식.*취득", "자사주 매입 결정"),
    (r"유상증자", "유상증자 결정"),
    (r"무상증자", "무상증자 결정"),
    (r"전환사채", "전환사채 발행 결정"),
    (r"최대주주.*변경", "최대주주 변경"),
    (r"영업.*잠정.*실적|잠정실적", "잠정 실적 발표"),
    (r"매출액.*손익구조", "매출·이익이 크게 바뀌었다는 공시"),
    (r"생산중단", "생산 중단"),
    (r"영업정지", "영업 정지"),
    (r"분기보고서", "분기 보고서 제출"),
    (r"반기보고서", "반기 보고서 제출"),
    (r"사업보고서", "사업 보고서 제출"),
    (r"기업설명회|\bIR\b", "기업설명회 개최"),
]


def spoken_disclosure(title: str) -> str:
    """'[기재정정]생산중단' → '생산 중단 정정 공시'. 모르는 서식은 괄호·가운뎃점만 정리."""
    t = title.replace(" ", "")
    fix = bool(re.search(r"\[?(기재|첨부|발행조건)?정정\]?", t))
    t2 = re.sub(r"\[[^\]]*\]", "", t)
    for pat, words in _SPOKEN:
        if re.search(pat, t2):
            return words + (", 내용을 고친 정정 공시" if fix else "")
    plain = re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", "", title).replace("ㆍ", " ").replace("(", " ").replace(")", " ")).strip()
    return plain + (", 정정 공시" if fix else "")


def plain_disclosure(title: str) -> str:
    for keys, words in _PLAIN:
        if any(k in title for k in keys):
            return words
    return "중요한"




def easy_move(rate: float) -> str:
    """퍼센트 대신 '조금/꽤/많이'."""
    if abs(rate) < 0.05:
        return "거의 그대로예요"
    size = "조금" if abs(rate) < 2 else "꽤" if abs(rate) < 5 else "많이"  # 하루 1%대는 '조금'이 자연스러움
    return f"{size} {'올랐어요' if rate > 0 else '떨어졌어요'}"


def plain_news(title: str, name: str = "") -> str:
    """뉴스 제목은 길고 어려우니 뜻이 통하는 가장 긴 조각 하나만 (첫 조각은 '삼성전자 10곳'처럼 토막일 때가 많음). 영문 약어 조각은 건너뛰고 8어절까지."""
    key = name.replace(" ", "")
    parts = []
    for part in headline(title).split(","):
        p = part.strip()
        if key and p.replace(" ", "").startswith(key):
            p = p[len(name):].strip(" ,.:·-") if p.startswith(name) else p
        if len(p.split()) < 3 or re.search(r"[A-Za-z]{2,}", p):
            continue
        parts.append(p)
    if not parts:
        return ""
    return " ".join(max(parts, key=lambda x: len(x.split())).split()[:8])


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
