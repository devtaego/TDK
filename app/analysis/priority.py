"""브리핑 항목 우선순위 점수 (0~100). 높은 순으로 MAX_ITEMS 개를 읽는다 (2026-12-09 정리).

원칙: 내 포트폴리오에 얼마나 걸려 있나를 먼저 본다. 같은 사건이면 많이 가진 종목이 위로 간다.
  보유 연관도 P = min(보유 비중 / 20%, 1). 20% 이상 가진 종목은 1, 관심 종목(보유 0)은 0.
  20% = 개인투자자 평균 국내 주식 보유 4.91종목(자본시장연구원 2026-02)을 똑같이 나눈 한 종목 몫.
사건 사이 순서는 그 사건이 평소보다 몇 배 움직였나(데이터팀 측정)를 따른다:
  이상 변동 ≥ 3배(정의) > 측정한 공시 중앙 1.6배(1.2~4.6) > 거시 발표 다음 날 업종 중앙 1.13배.
근거와 출처: 브리핑-순서-근거.md

| 항목 | 점수 | 범위 |
|---|---|---|
| 자산 요약 | 고정 | 100 |
| 이번 주 자산 변화 (주말) | 고정 | 95 |
| 이상 변동 | 50 + 25 × 세기 + 25 × P. 세기 = min(|z| ÷ 기준값, 4) ÷ 4 | 50 ~ 100 |
| 새 공시 | 30 + 30 × 공시 중요도 + 15 × P. 회사 상태가 바뀌는 공시(중요도 1.0: 거래정지·상장폐지·합병 등)는 75 + 15 × P | 39 ~ 75, 75 ~ 90 |
| 미국 증시 | 40 + 20 × min(미국 지수 크기, 2) + 20 × 미국 종목 비중, 최대 90. 크기 = 오늘 등락 ÷ 평소(60일) 변동폭 | 40 ~ 90 |
| 자산 영향 | 30 + 40 × 오늘 내 자산 변동에서 그 종목 몫 | 30 ~ 70 |
| 다가올 일정 (거시) | 10 × 달력 별 × (1 + 과거에 반응한 업종의 내 보유 비중) | 5 ~ 60 |
| 다가올 일정 (내 종목 공시) | 10 × 3 × 공시 중요도 × (1 + 보유 비중) | 9 ~ 60 |
| 국내 지표 | 고정 | 25 |

새 공시는 자산 요약(100)을 넘지 않는다 (예전에는 중요도 1.0 공시가 110 까지 올라갔다).
회사 상태가 바뀌는 공시는 조금만 가졌어도 다른 공시보다 위다 (그 종목 전체가 걸린 일이라서).
뉴스는 브리핑 항목으로 읽지 않는다. 이상 변동의 근거(cause)로만 쓴다.
"""

FULL_WEIGHT = 0.20  # 이 비중 이상 가진 종목은 보유 연관도 1 (평균 4.91종목 → 한 종목 약 20%)


def holding(weight: float) -> float:
    """보유 연관도 0~1."""
    return max(0.0, min((weight or 0.0) / FULL_WEIGHT, 1.0))


def strength(z: float, k: float) -> float:
    """이상 변동 세기 0~1: 기준값 k 대비 몇 배 넘었나, 4배에서 멈춘다 (팀 판정은 k_on, 자체 판정은 anomaly.Z_THRESHOLD)."""
    return min(abs(z or 0.0) / (k or 1.0), 4.0) / 4.0


def anomaly(z: float, k: float, weight: float) -> float:
    return round(50 + 25 * strength(z, k) + 25 * holding(weight), 2)


def disclosure(base: float, weight: float) -> float:
    """base: 공시 중요도 0~1 (importance.base_score). 1.0 = 회사 상태가 바뀌는 공시."""
    if base >= 1.0:
        return round(75 + 15 * holding(weight), 2)
    return round(30 + 30 * base + 15 * holding(weight), 2)


US_SIZE_CAP = 2.0  # 미국 지수 크기는 평소의 2배에서 멈춘다
OVERSEAS_MAX = 90  # 자산 요약(100)·주간 변화(95) 아래


def overseas(us_weight: float, us_z: float | None = None) -> float:
    """미국 증시 점수 (2026-12-10 측정으로 바꿈, 기준-전체-검토-1210.md 4절).
    us_z: 미국 지수 등락이 평소(60일 표준편차)의 몇 배인가. 미국이 평소의 1배 이상 움직인 다음 날(2019~ 28% 날)
    코스피 시가는 91~93% 같은 방향으로 열리고 시가 갭도 두 배라(1배 미만이면 67%), 미국 종목이 없어도 중요하다.
    예전 식 40 + 40 × 미국 종목 비중은 국내 종목만 가진 사람에게 늘 40 이었다."""
    size = min(abs(us_z or 0.0), US_SIZE_CAP)
    return round(min(40 + 20 * size + 20 * max(0.0, min(us_weight, 1.0)), OVERSEAS_MAX), 2)


def impact(share_of_move: float) -> float:
    return round(30 + 40 * share_of_move, 2)


def macro_schedule(stars: int | None, exposed_weight: float = 0.0) -> float:
    """달력 별이 없으면(미국 일정 등) 5. exposed_weight: 그 발표에 과거 반응한 업종의 내 보유 비중 합."""
    return round(10 * stars * (1 + max(0.0, min(exposed_weight, 1.0))), 2) if stars else 5


SUMMARY, WEEKLY, MACRO = 100, 95, 25
