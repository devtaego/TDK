"""하루 알림 예산 (기본 2개)을 쓰는 규칙.

먼저 온 순서대로 칸을 다 써 버리면, 오후에 더 큰 변동이 와도 알릴 수 없다. 그래서
1) 첫 칸은 기준(이상 변동·주요 공시)을 넘으면 바로 쓴다.
2) 마지막 칸은 아껴 둔다: 오늘 이미 보낸 알림보다 확실히 더 중요할 때(점수 1.2배 이상)만 쓴다.
   단 장 마감이 가까우면(14:30 이후) 아낄 이유가 없으니 기준만 넘으면 쓴다.
3) 같은 때 여러 종목이 함께 움직이면 알림 하나로 묶는다 (칸을 아끼고, 시장 전체 흐름이라는 정보도 준다).
못 보낸 알림은 버리지 않고 다음 브리핑에서 들려준다.

점수: 이상 변동 50 + |z|×5 (z = 평소 하루 변동폭 대비 배수), 주요 공시 20 + 중요도×30.
"""
from __future__ import annotations

from datetime import time

RESERVE_RATIO = 1.2
RELEASE_AT = time(14, 30)  # 이 시각 이후엔 마지막 칸을 아끼지 않는다


def anomaly_score(z: float) -> float:
    return 50 + abs(z) * 5


def allow(sent_scores: list[float], cap: int, score: float, now: time) -> bool:
    """오늘 이미 보낸 알림 점수들(sent_scores)을 보고, 이번 알림(score)을 보낼지."""
    used = len(sent_scores)
    if used >= cap:
        return False
    if used < cap - 1 or now >= RELEASE_AT:  # 마지막 칸이 아니거나 장 마감 무렵
        return True
    return score >= max(sent_scores, default=0) * RESERVE_RATIO
