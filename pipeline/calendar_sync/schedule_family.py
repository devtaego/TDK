"""일정 키 → 발표 family 해석.

왜 필요한가
    사건에서 **발표 family 를 거슬러 갈 길이 없었다.** `type_code` 만으로는 안 정해진다 —
    `MACRO_RELEASE.INFLATION` 은 CPI 와 PPI 둘이고, `MACRO_RELEASE.GROWTH` 는
    GDP·GNI·NATIONAL_ACCOUNTS 셋이다. 그래서 종목 중요도를 고를 때 어느 프로필을
    써야 하는지 알 수 없었다.

    그런데 `events.case_key` 가 이미 구조화되어 있었다.

        KR:BOK:PPI:2026-11:preliminary
        KR:MODS:CPI:2026-12:release
        KR:BOK:RATE_DECISION:2026-11-26
        └┬┘ └┬┘ └┬┘
         │   │   └ 지표 ← family 가 여기 있다
         │   └ 기관
         └ 국가

    제목을 파싱하지 않는다. 마이그레이션도 필요 없다. 키를 읽으면 된다.

지표 어휘
    `sync_bok_schedule`(마이그레이션 04)이 정규식으로 받아들이는 키가 전부다.
    새 지표를 수집기에 추가하면 **여기도 같이 고쳐야 한다.** 안 고치면 멈춘다.
"""
import re

#: 일정 키의 지표 코드 → 반응 분석 family.
#: None 은 "이 지표에는 대응하는 반응 분석 family 가 없다" 는 뜻이다. 추측하지 않는다.
INDICATOR_TO_FAMILY = {
    "RATE_MEETING": "RATE",      # 수집 시점 키
    "RATE_DECISION": "RATE",     # sync 가 case_key 로 바꿔 쓰는 키
    "PPI": "PPI",
    "CPI": "CPI",
    "GDP": "GDP",
    "GNI": "GNI",
    "BOP": "BOP",
    "M2": None,                  # MACRO_RELEASE.MONEY_SUPPLY — 반응 분석 family 가 없다
    # 2026-12-08 추가 (TDK pipeline/calendar_sync): 국가데이터처 보도계획·한국은행 공표일정
    "LABOR": "LABOR",            # 고용동향 — MACRO_RELEASE.LABOR
    "INDUSTRY": "INDUSTRY",      # 산업활동동향 — MACRO_RELEASE.PRODUCTION_TRADE
    "NATIONAL_ACCOUNTS": "NATIONAL_ACCOUNTS",  # 연간 국민계정 — MACRO_RELEASE.GROWTH
}

#: 반응 분석은 12 family 를 재는데 일정 수집기는 9개를 만든다 (2026-12-08 전에는 6개).
#: 나머지는 아직 일정을 수집하지 않는다 (docs/07-open-items.md A12).
FAMILIES_WITHOUT_SCHEDULE = (
    # 수출입(산업통상부 최초·관세청 확정)은 공식 발표 일정표를 못 찾았다. 주택(한국부동산원)은 반응 표본 0 이라 보류
    "TRADE", "TRADE_FINAL", "TRADE_DETAIL", "HOUSING",
)

KEY_RE = re.compile(r"^(?P<country>[A-Z]{2}):(?P<agency>[A-Z]+):(?P<indicator>[A-Z0-9_]+):")


class UnknownIndicator(Exception):
    """지표 코드를 모른다. 추측하지 않고 멈춘다."""


def indicator_of(key: str) -> str:
    """일정 키 또는 case_key 에서 지표 코드를 뽑는다.

    기업 사건의 case_key(`005930:1:...`, `20261204800397:...`)는 이 꼴이 아니므로 거절한다.
    """
    m = KEY_RE.match((key or "").strip())
    if not m:
        raise UnknownIndicator(
            f"거시 일정 키 꼴이 아니다: {key!r}\n"
            f"기대하는 꼴: <국가>:<기관>:<지표>:... (예: KR:BOK:PPI:2026-11:preliminary)")
    return m.group("indicator")


def family_for(key: str) -> str | None:
    """일정 키 → family. 대응 family 가 없으면 None, 모르는 지표면 멈춘다."""
    indicator = indicator_of(key)
    if indicator not in INDICATOR_TO_FAMILY:
        known = ", ".join(sorted(INDICATOR_TO_FAMILY))
        raise UnknownIndicator(
            f"모르는 지표 코드: {indicator!r} (키: {key!r})\n"
            f"아는 지표: {known}\n"
            f"수집기에 새 지표를 넣었다면 schedule_family.py 의 INDICATOR_TO_FAMILY 에도 넣는다.")
    return INDICATOR_TO_FAMILY[indicator]


def is_macro_key(key: str) -> bool:
    """거시 일정 키인가. 기업 사건 키는 False."""
    try:
        indicator_of(key)
    except UnknownIndicator:
        return False
    return True


def validate_schedules(keys) -> list[str]:
    """수집기가 낸 키 전부가 해석되는지 본다. 문제 목록을 돌려준다."""
    problems = []
    for key in keys:
        try:
            family_for(key)
        except UnknownIndicator as e:
            problems.append(str(e).splitlines()[0])
    return problems
