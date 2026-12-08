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


# 기본 중요도에 가중치를 곱한 최종 점수
def score(item: NewsItem, weight: float) -> float:
    """weight: 보유 비중(0~1). 관심종목은 0으로 넘기면 기본 점수의 절반 수준."""
    base = base_score(item)
    if base >= 1.0:  # 거래정지·유상증자 등은 조금만 가졌어도 다른 소식보다 먼저 (나머지는 최대 1.35)
        return round(2 + weight, 3)
    return round(base * (0.5 + weight), 3)
