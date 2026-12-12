"""아이폰 '키바 전용 언어 모델' 학습 자료 (iOS 17 SFCustomLanguageModelData).

앱이 이 문장 목록을 받아 기기 안에서 언어 모델을 만들고, 기기 안 받아쓰기에 붙인다.
- 전 종목 이름(한 번씩) + 줄임말·미국 종목 + 자주 묻는 질문 틀 × 주요 종목(여러 번)
- 소리는 쓰지 않는다. 글자 목록만.
"""
from __future__ import annotations

import hashlib

TEMPLATES = ["{n}", "{n} 얼마야", "{n} 지금 얼마야", "{n} 왜 올랐어", "{n} 왜 떨어졌어", "{n} 어때",
             "{n} 뉴스 있어", "{n} 공시 알려줘", "{n} 차트 보여줘", "{n} 외국인 수급 어때", "{n} 열 주 사 줘"]
GENERAL = ["키바야", "내 계좌 어때", "오늘 얼마 벌었어", "내 수익률 알려줘", "코스피 어때", "코스닥 어때", "나스닥 어때",
           "환율 얼마야", "엔화 환율", "미국 증시 어땠어", "이번 주 일정 알려줘", "기준금리 얼마야", "브리핑 들려줘",
           "그만", "다시 말해 줘", "주문 화면 열어 줘", "매수", "매도", "시장가", "지정가", "호가창 보여줘"]


def phrases(limit_names: int = 4000) -> list[tuple[str, int]]:
    from .services import market as m
    listed = {}
    try:
        listed = m._listed_names() or {}
    except Exception:
        listed = m._listed or {}
    names = list(dict.fromkeys(list(m._held_names) + list(m.NAME_TO_CODE) + [k for k in m.US_STOCKS if not k.isascii()]))
    focus = names[:300]  # 보유·줄임말·미국 종목: 질문 틀까지
    out: dict[str, int] = {}
    for g in GENERAL:
        out[g] = 20
    for n in focus:
        for t in TEMPLATES:
            out[t.format(n=n)] = max(out.get(t.format(n=n), 0), 5)
    for n in list(listed)[:limit_names]:  # 전 종목: 이름만, 템플릿 두 개
        out.setdefault(n, 2)
        out.setdefault(f"{n} 얼마야", 1)
        out.setdefault(f"{n} 왜 올랐어", 1)
    return list(out.items())


def payload() -> dict:
    ps = phrases()
    ver = hashlib.sha1("\n".join(f"{p}\t{c}" for p, c in ps).encode()).hexdigest()[:10]
    return {"version": ver, "locale": "ko_KR", "phrases": ps}
