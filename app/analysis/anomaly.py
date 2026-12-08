"""이상 변동 감지: 종목별 평소 움직임(최근 20일 일간 수익률의 표준편차)과 오늘 변동 폭을 비교."""
import statistics
from dataclasses import dataclass

Z_THRESHOLD = 2.5  # 평소의 2.5배 이상이면 '이상 변동'
MIN_MOVE = 3.0  # 변동성이 아주 낮은 종목이 1%만 움직여도 울리는 걸 막는 최소 등락률(%)


# 이상 변동 판정 결과 (z 점수, 기준선 등)
@dataclass
class Anomaly:
    z: float  # 오늘 등락률 / 평소 일간 변동폭
    daily_vol: float  # 평소 일간 변동폭(%)
    is_anomaly: bool


# 오늘 등락률이 최근 기준선에서 얼마나 벗어났는지 판정
def detect(history: list[float], today_rate: float) -> Anomaly:
    if len(history) < 6:
        return Anomaly(z=0.0, daily_vol=0.0, is_anomaly=False)
    rets = [(b / a - 1) * 100 for a, b in zip(history, history[1:]) if a]
    vol = statistics.pstdev(rets) or 0.01
    z = today_rate / vol
    return Anomaly(z=z, daily_vol=vol, is_anomaly=abs(z) >= Z_THRESHOLD and abs(today_rate) >= MIN_MOVE)
