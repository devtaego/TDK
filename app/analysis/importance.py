"""중요도 (0~1). briefing 브랜치 규칙 (2026-12-08 사용자 결정, 2026-12-09 backend 판으로 합침):
  - 거시 경제 지표(일정)  → 달력 중요도 (calendar_stars 1~3, 발표 자체의 정적 우선순위) — macro_importance
  - 공시                  → 측정된 주가 반응(변동성)을 중요도로 바꾼 값 — base_score (아래)
  두 값 모두 0~1 눈금이라 나란히 비교할 수 있다 (★3 = 1.0 ↔ 평소보다 확실히 4배 이상 움직이는 공시 = 1.0).

뉴스·공시 점수 = 기본 점수 × (0.5 + 내 보유 비중).

공시 기본 점수
  1. 데이터팀이 반응을 잰 12개 유형 (잠정실적·공급계약·배당·자사주·증자·감자 등) → 칸의 반응 크기
       strong(확실히 크고 1.3배 이상) = 0.7 + 0.1 × (배수 − 1), 최대 1.0  → 푸시·원인 설명 기준(0.7)을 넘는다
       weak(확실히 크지만 1.3배 미만) = 0.5,  none(평소와 구분 안 됨) = 0.3
  2. 반응을 재지 않은 공시
       - 합병·분할·최대주주변경·거래정지·상장폐지·관리종목·횡령·배임·회생·부도·영업정지·소송 → 1.0
         (주가 반응 측정 대상이 아니라 회사 상태가 바뀌는 사건이라 그대로 알린다)
       - 정정·결과보고서·자회사 경영사항 등 데이터팀이 측정에서 뺀 공시 → 0.3
       - 그 밖(타법인주식·시설투자 등) → 0.5 (근거가 없어 알림 기준 아래로 둔다)
       - 예외: 앱이 따로 잰 유형 중 데이터팀이 weak 로 본 배당보다 확실히 큰 것 (LOCAL_MEASURED, 12-10) → strong 규칙
  3. 측정 표를 못 읽었을 때(DB 연결 없음)만 키워드 표(아래 DISCLOSURE_HIGH·MID)로 대신한다
     (reaction_basis = 'table_missing')
"""
from ..schemas import NewsItem
from . import disclosure_reaction as dr

LEVEL_SCORE = {"weak": 0.5, "none": 0.3}

# 데이터팀 12개 유형 밖이라 앱이 따로 잰 공시 (12-10, DART 2019~ 코스피·코스닥, 시장조정 |AR| ÷ 평소 |잔차| 중앙값,
# 부트스트랩 95% 구간). 이 측정은 팀 방식보다 값이 크게 나온다 (현금배당: 팀 weak 1.16 ↔ 이 측정 1.35, 1.28~1.40).
# 그래서 '1.3배 이상'이 아니라 **구간 하한이 같은 방법으로 잰 배당의 상한(1.40)보다 큰** 유형만 strong 으로 넣는다.
#   넣음: 전환사채 발행 1.54 (1.44~1.63, 1,399건)
#   안 넣음: 신주인수권부사채 1.70 (1.19~2.35, 107건: 구간이 넓다), 신규시설투자 1.39 (1.24~1.57), 교환사채 1.18,
#           타법인주식 취득·처분 1.23·1.24, 유형자산 1.09·0.86, 주총 1.19, IR 1.11, 대량보유 1.14, 임원 소유 1.09
#   합병 1.25·분할 3.18·최대주주변경 1.73·소송 1.21·횡령배임 0.99 는 반응과 상관없이 회사 상태 사건(CRITICAL, 1.0)으로 알린다
# (표제 낱말, 말할 이름, 배율 중앙값). 근거: 자체-기준-근거-보강과-대안.md
LOCAL_MEASURED = [("전환사채권발행결정", "전환사채 발행", 1.54)]


def local_measured(title: str) -> tuple[str, float] | None:
    t = title.replace(" ", "")
    return next(((name, rel) for key, name, rel in LOCAL_MEASURED if key in t), None)
CRITICAL = ["합병", "분할", "최대주주변경", "거래정지", "상장폐지", "관리종목", "횡령", "배임", "회생", "부도",
            "영업정지", "소송"]

# 측정 표가 없을 때만 쓰는 키워드 표 (상 1.0 / 중 0.7). 측정 안 된 공시의 '그 밖 0.5' 판단에도 MID 를 쓴다
DISCLOSURE_HIGH = [
    "유상증자", "무상증자", "감자", "합병", "분할", "최대주주변경", "거래정지", "매매거래정지",
    "상장폐지", "관리종목", "횡령", "배임", "회생", "부도", "영업정지", "소송",
]
DISCLOSURE_MID = [
    "공급계약", "판매ㆍ공급", "잠정실적", "영업(잠정)실적", "자기주식취득", "자기주식처분",
    "배당", "타법인주식", "전환사채", "신주인수권", "교환사채", "시설투자",
]
NEWS_KEYWORDS = {
    "실적": 0.2, "수주": 0.2, "공급계약": 0.25, "인수": 0.2, "합병": 0.25,
    "리콜": 0.25, "제재": 0.25, "압수수색": 0.3, "소송": 0.2, "목표가": 0.1,
    "급등": 0.15, "급락": 0.15, "강세": 0.05, "약세": 0.05,
}


def base_score(item: NewsItem) -> float:
    t = item.title.replace(" ", "")
    if item.source == "disclosure":
        if item.reaction_level == "strong":
            return round(min(1.0, 0.7 + 0.1 * ((item.typical or dr.STRONG_RELATIVE) - 1)), 3)
        if item.reaction_level:
            return LEVEL_SCORE[item.reaction_level]
        typ = item.reaction_type or dr.event_type(item.title)
        if typ and item.reaction_basis in ("table_missing", ""):  # 측정 표를 못 읽었다: 키워드 표
            return keyword_score(t)
        if any(k in t for k in CRITICAL):  # 거래정지는 측정 제외 목록에도 있지만 알려야 하는 사건이다
            return 1.0
        if dr.excluded(item.title):
            return 0.3
        if m := local_measured(item.title):
            return round(min(1.0, 0.7 + 0.1 * (m[1] - 1)), 3)
        return 0.5 if any(k in t for k in DISCLOSURE_MID) else 0.3
    return min(0.4 + sum(w for k, w in NEWS_KEYWORDS.items() if k in t), 0.9)


def keyword_score(t: str) -> float:
    if any(k in t for k in DISCLOSURE_HIGH):
        return 1.0
    if any(k in t for k in DISCLOSURE_MID):
        return 0.7
    return 0.3


# 기본 중요도에 가중치를 곱한 최종 점수
def score(item: NewsItem, weight: float) -> float:
    """weight: 보유 비중(0~1). 관심종목은 0으로 넘기면 기본 점수의 절반 수준."""
    base = base_score(item)
    if base >= 1.0:  # 거래정지·크게 움직이는 공시 등은 조금만 가졌어도 다른 소식보다 먼저 (나머지는 최대 1.35)
        return round(2 + weight, 3)
    return round(base * (0.5 + weight), 3)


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


