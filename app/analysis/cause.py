"""'왜 움직였나' 설명.

등락 원인을 확정할 수는 없어서, 확인된 근거 중 가장 가까운 것 하나를 골라 "~로 보여요"로 말한다.
우선순위: 오늘 공시 > 관련 뉴스 > 시장 전체 흐름 > 평소 범위 안 > 확인된 이유 없음
"""
import re
from dataclasses import dataclass

from ..schemas import NewsItem
from ..speech import headline
from . import importance


@dataclass
class Cause:
    kind: str  # disclosure / news / market / normal / unknown
    text: str  # 이유 문장 (종목명 없이)
    item: NewsItem | None = None


def _clean(title: str) -> str:
    return title.replace("ㆍ", " ").replace("(", " ").replace(")", " ").replace("  ", " ").strip()


def explain(rate: float, z: float, discs: list[NewsItem], news: list[NewsItem],
            peer_rates: list[float]) -> Cause:
    """rate: 오늘 등락률(%), z: 평소 변동폭 대비 배수, peer_rates: 다른 보유 종목 등락률."""
    if discs:
        d = max(discs, key=importance.base_score)
        if importance.base_score(d) >= 0.7:
            return Cause("disclosure", f"오늘 나온 {_clean(d.title)} 공시 영향으로 보여요", d)
    if news:
        n = max(news, key=importance.base_score)
        h = re.sub(r"[\s,]*(이런|이렇게|이같은)$", "", headline(n.title))  # 제목이 '이런'으로 끝나면 '이런, 이런 보도가'가 되지 않게
        # 제목을 한 덩어리로 ("삼성전자, 하이닉스 반등, 코스피…"처럼 쉼표가 많은 제목이 문장과 섞이지 않게)
        last = h.rstrip()[-1:] if h else ""
        ra = "이라는" if last and "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "라는"
        return Cause("news", f"관련해서 ‘{h}’{ra} 보도가 있었어요", n)
    same = [r for r in peer_rates if (r > 0) == (rate > 0) and abs(r) >= abs(rate) * 0.5]
    if peer_rates and len(same) >= max(2, len(peer_rates) * 0.6):
        return Cause("market", "개별 이슈보다는 시장 전체 흐름을 따라 움직인 것으로 보여요")
    if abs(z) < 1.5:
        return Cause("normal", "평소 움직이는 범위 안이라 특별한 이유를 찾기는 어려워요")
    return Cause("unknown", "평소보다 크게 움직였는데, 확인된 공시나 뉴스는 아직 없어요")
