"""브리핑 뉴스 카드의 한 줄 요약 (12/10).

기사 제목을 그대로 읽는 대신, 제목 + 뉴스 검색이 준 본문 앞부분만 근거로 '무슨 내용인지' 한 문장으로 줄인다.
- LLM 키가 없거나, 하루 상한을 넘었거나, 3.5초 안에 답이 없거나, 투자 권유·예측처럼 들리면 None → 원래 제목 문장을 쓴다.
- 같은 기사는 한 번만 요약하고 서버가 켜져 있는 동안 재사용한다.
"""
import asyncio
import logging
import re

from . import budget
from .config import settings

log = logging.getLogger("kiba")
_cache: dict[str, str | None] = {}

PROMPT = (
    "아래 뉴스 제목과 본문 앞부분만 근거로, 이 기사가 무슨 내용인지 한국어 한 문장으로 요약하세요.\n"
    "- 귀로 듣는 문장: 45자 안팎, '~했어요', '~래요', '~예정이에요' 같은 존댓말로 끝내기\n"
    "- 근거에 없는 숫자·원인·전망은 쓰지 말 것. 투자 권유, 주가 예측 금지\n"
    "- 종목 이름으로 시작하지 말 것 (앞에서 이미 말함). 따옴표·마크다운 없이 문장만 출력\n\n"
    "종목: {name}\n제목: {title}\n본문 앞부분: {desc}"
)
_UNSAFE = re.compile(r"(사|파|매수하|매도하|담으|정리하)(세요|시길|는 게 좋)|추천|오를 (거|것)|내릴 (거|것)|떨어질 (거|것)|상승할 (거|것)|하락할 (거|것)|목표가|전망")


def _ok(text: str) -> str | None:
    t = re.sub(r"\s+", " ", (text or "").strip().strip('"\'“”')).strip()
    if not t or len(t) > 90 or _UNSAFE.search(t) or "\n" in t:
        return None
    if not re.search(r"[요다]\.?$", t):
        return None
    return t if t.endswith(".") else t + "."


async def _ask(name: str, title: str, desc: str) -> str | None:
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    r = await client.messages.create(model=settings.llm_model, max_tokens=120,
                                     messages=[{"role": "user", "content": PROMPT.format(name=name, title=title, desc=desc)}])
    return _ok(" ".join(b.text for b in r.content if b.type == "text"))


async def one_line(name: str, title: str, desc: str, key: str = "", timeout: float = 3.5) -> str | None:
    k = key or title
    if k in _cache:
        return _cache[k]
    if not settings.llm_enabled or not desc or not budget.take_llm():
        return None
    try:
        out = await asyncio.wait_for(_ask(name, title, desc), timeout)
    except Exception as e:  # 시간 초과·네트워크 오류: 제목 문장으로
        log.warning("news summary skip: %s", type(e).__name__)
        return None
    _cache[k] = out
    return out


_pending: dict[str, asyncio.Task] = {}


def cached_or_start(name: str, title: str, desc: str, key: str = "") -> str | None:
    """이미 만든 요약이면 바로 돌려주고, 없으면 뒤에서 만들기 시작하고 None (브리핑 응답을 붙잡지 않게)."""
    k = key or title
    if k in _cache:
        return _cache[k]
    if k not in _pending and settings.llm_enabled and desc:
        t = asyncio.ensure_future(one_line(name, title, desc, k, timeout=8))
        _pending[k] = t
        t.add_done_callback(lambda _t: _pending.pop(k, None))
    return None
