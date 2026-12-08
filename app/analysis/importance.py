"""뉴스·공시 중요도 점수 (0~1+). 키워드 가중치 × 내 보유 비중."""
from ..schemas import NewsItem

DISCLOSURE_HIGH = [
    "유상증자", "무상증자", "감자", "합병", "분할", "최대주주변경", "거래정지",
    "상장폐지", "관리종목", "횡령", "배임", "회생", "부도", "영업정지", "소송",
]
DISCLOSURE_MID = [
    "공급계약", "잠정실적", "영업(잠정)실적", "자기주식취득", "자기주식처분",
    "배당", "타법인주식", "전환사채", "신주인수권", "교환사채", "시설투자", "생산중단",
]
NEWS_KEYWORDS = {
    "실적": 0.2, "수주": 0.2, "공급계약": 0.25, "인수": 0.2, "합병": 0.25,
    "리콜": 0.25, "제재": 0.25, "압수수색": 0.3, "소송": 0.2,
    "급등": 0.15, "급락": 0.15, "강세": 0.05, "약세": 0.05,
}


# 공시·뉴스 종류에 따른 기본 중요도
def base_score(item: NewsItem) -> float:
    t = item.title.replace(" ", "")
    if item.source == "disclosure":
        if any(k in t for k in DISCLOSURE_HIGH):
            return 1.0
        if any(k in t for k in DISCLOSURE_MID):
            return 0.7
        return 0.3
    return min(0.4 + sum(w for k, w in NEWS_KEYWORDS.items() if k in t), 0.9)


# 공시 예정 일정(air.events KR:KIND:…)의 유형 → 그 일정을 알린 공시 이름. 반응 칸·키워드 표를 이 이름으로 찾는다
ISSUER_SCHEDULE_DISCLOSURE = {
    "CAPITAL.EQUITY_ISSUE": "유상증자결정",          # 측정 유형 '유상증자'
    "GOVERNANCE.MEETING_VOTE": "주주총회소집결의",    # 측정하지 않은 공시 → 0.3
    "EARNINGS.IR_EVENT": "기업설명회(IR)개최",        # 측정하지 않은 공시 → 0.3
}
# TODO(2026-12-09): 주주총회·기업설명회는 마이그레이션 27 로 새로 들어온 사건이라 데이터팀 공시 반응 측정(12개 유형)에
# 없다 → 주가 반응이 산정되지 않아 0.3 기본값. 측정 칸이 생기면 disclosure_reaction.TYPE_RULES 에 유형을 더한다


# 거시 일정의 브리핑 점수
def schedule_score(stars: int | None) -> float:
    """달력 별 하나 10점: ★3 30 · ★2 20 · ★1 10. 달력 중요도가 없는 일정(미국 지표 등)은 5 (briefing 브랜치와 같은 값)."""
    return 10 * stars if stars else 5


# 내 종목 공시 일정의 브리핑 점수
def issuer_schedule_score(base: float, weight: float) -> float:
    """그 공시의 별점 × (1 + 보유 비중), 별 하나 10점 (2026-12-09 사용자 결정, briefing 브랜치와 같은 식).
    공시 중요도(0~1)는 별점 3개 = 1.0 눈금이라 별점 = 3 × base."""
    return round(10 * 3 * base * (1 + weight), 2)


# 기본 중요도에 가중치를 곱한 최종 점수
def score(item: NewsItem, weight: float) -> float:
    """weight: 보유 비중(0~1). 관심종목은 0으로 넘기면 기본 점수의 절반 수준."""
    base = base_score(item)
    if base >= 1.0:  # 거래정지·유상증자 등은 조금만 가졌어도 다른 소식보다 먼저 (나머지는 최대 1.35)
        return round(2 + weight, 3)
    return round(base * (0.5 + weight), 3)
