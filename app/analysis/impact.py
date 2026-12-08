"""개인 자산 영향도: 보유 비중 × 가격 변동으로 '내 돈이 얼마나 움직였나'를 계산."""
from dataclasses import dataclass

from ..schemas import Holding


# 종목 하나의 보유 비중과 손익 기여
@dataclass
class Impact:
    holding: Holding
    weight: float  # 포트폴리오 내 비중 (0~1)
    delta: float  # 오늘 평가금액 변화(원)
    share_of_move: float  # 전체 자산 변동 중 이 종목이 차지하는 몫 (0~1)


# 보유 종목별 영향과 전체 평가금액·당일 손익 계산
def portfolio_impacts(holdings: list[Holding]) -> tuple[list[Impact], float, float]:
    """(영향도 큰 순 정렬 목록, 총 평가금액, 오늘 총 변동액)"""
    total = sum(h.value for h in holdings) or 1.0
    deltas = []
    for h in holdings:
        prev = h.value / (1 + h.change_rate / 100)
        deltas.append(h.value - prev)
    abs_sum = sum(abs(d) for d in deltas) or 1.0
    impacts = [
        Impact(holding=h, weight=h.value / total, delta=d, share_of_move=abs(d) / abs_sum)
        for h, d in zip(holdings, deltas)
    ]
    impacts.sort(key=lambda i: abs(i.delta), reverse=True)
    return impacts, total, sum(deltas)


# 산 금액 대비 전체 수익률(%)
def total_profit_rate(holdings: list[Holding]) -> float:
    cost = sum(h.qty * h.avg_price for h in holdings)
    return (sum(h.value for h in holdings) / cost - 1) * 100 if cost else 0.0
