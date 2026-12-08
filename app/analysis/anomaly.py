"""이상 변동 감지 (키바 자체 판정): 종목별 평소 움직임(최근 20일 일간 수익률의 표준편차)과 오늘 변동 폭을 비교.

정본은 데이터팀 판정(흐름 5 종가·흐름 6 장중, air.anomaly_signals)이다. 이 규칙은 팀 판정이 없는 종목에만 쓰고,
쓸 때는 "자체 판정" 이라고 밝힌다 (LOCAL_NOTE, data.source='local').

과거 시세로 센 빈도 (2022-01 ~ 2026-12, 보통주 2,682종목, 2026-12-08):
  종가 판정  종목당 연 10.3회 (월 0.86회) — 데이터팀 선택 범위(월 0.5~2.0) 안. 다만 알림의 21% 가
            종목 10% 이상이 한꺼번에 울린 날(시장 급락일)에 몰린다. 시장 지수를 빼면 5% 로 준다
  장중 판정  종목당 연 27회 (월 2.3회), 58% 가 몰린 날. 보유 10종목이면 하루 1.1건
  자세한 표: 프로젝트 문서 '자체이상변동_빈도점검_2026-12-08'
"""
import statistics
from dataclasses import dataclass

Z_THRESHOLD = 2.5  # 평소의 2.5배 이상이면 '이상 변동'
MIN_MOVE = 3.0  # 변동성이 아주 낮은 종목이 1%만 움직여도 울리는 걸 막는 최소 등락률(%)


def local_note(mode: str) -> str:
    """자체 판정이라는 표시 (말하는 문장 끝에 붙인다)."""
    if mode == "investor":
        return "자체 판정(20일 변동폭)."
    return "데이터팀 판정이 없는 종목이라 키바 자체 기준(최근 20일 변동폭)으로 본 거예요."


@dataclass
class Anomaly:
    z: float  # 오늘 등락률 / 평소 일간 변동폭
    daily_vol: float  # 평소 일간 변동폭(%)
    is_anomaly: bool


def detect(history: list[float], today_rate: float) -> Anomaly:
    if len(history) < 6:
        return Anomaly(z=0.0, daily_vol=0.0, is_anomaly=False)
    rets = [(b / a - 1) * 100 for a, b in zip(history, history[1:]) if a]
    vol = statistics.pstdev(rets) or 0.01
    z = today_rate / vol
    return Anomaly(z=z, daily_vol=vol, is_anomaly=abs(z) >= Z_THRESHOLD and abs(today_rate) >= MIN_MOVE)
