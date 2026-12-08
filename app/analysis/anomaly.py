"""이상 변동 감지 (키바 자체 판정).

정본은 데이터팀 판정(흐름 5 종가·흐름 6 장중, air.anomaly_signals)이다. 이 규칙은 팀 판정이 없는 종목에만,
**장이 끝난 뒤 종가로만** 쓰고, 쓸 때는 "자체 판정" 이라고 밝힌다 (local_note, data.source='local').

규칙 (detect_adjusted, 2026-12-08 사용자 결정): 시장 지수 등락을 뺀 초과 등락으로 본다 (β=1)
  e = 종목 등락률 − 그 종목 시장 지수(코스피/코스닥) 등락률
  평소 변동폭 = 직전 20거래일 e 의 모표준편차,  |종목 등락률| ≥ 3% 이고 |e| ÷ 평소 변동폭 ≥ 2.5
  지수 일봉을 못 받으면 예전 규칙(detect: 지수를 빼지 않음)으로 대신하고 adjusted=False 로 남긴다

과거 시세로 센 빈도 (2022-01 ~ 2026-12, 보통주 2,682종목, 2026-12-08):
  예전 종가 판정   종목당 월 0.86회, 알림의 21% 가 종목 10% 이상이 한꺼번에 울린 날(시장 급락일)에 몰림
  지수 차감 (지금)  종목당 월 0.73회, 몰린 날 비중 5% — 데이터팀 β 를 써도 0.78회·5% 로 차이가 작다
  장중 자체 판정은 종목당 월 2.3회, 58% 가 몰린 날 → 껐다 (데이터팀 장중 판정 종목만 장중 알림)
  자세한 표: 프로젝트 문서 '자체이상변동_빈도점검_2026-12-08', 스크립트 dev-handoff/analysis/app-local-anomaly
"""
import statistics
from dataclasses import dataclass

Z_THRESHOLD = 2.5  # 평소의 2.5배 이상이면 '이상 변동'
MIN_MOVE = 3.0  # 변동성이 아주 낮은 종목이 1%만 움직여도 울리는 걸 막는 최소 등락률(%)


def local_note(mode: str, adjusted: bool = True) -> str:
    """자체 판정이라는 표시 (말하는 문장 끝에 붙인다)."""
    basis = "최근 20일 변동폭, 시장 지수 차감" if adjusted else "최근 20일 변동폭"
    if mode == "investor":
        return f"자체 판정({basis})."
    return f"데이터팀 판정이 없는 종목이라 키바 자체 기준({basis})으로 본 거예요."


@dataclass
class Anomaly:
    z: float  # 판정에 쓴 등락 / 평소 일간 변동폭 (adjusted 면 지수를 뺀 초과 등락 기준)
    daily_vol: float  # 평소 일간 변동폭(%)
    is_anomaly: bool
    adjusted: bool = False  # 시장 지수 등락을 뺐나
    excess: float | None = None  # 지수를 뺀 오늘 초과 등락(%)


def detect(history: list[float], today_rate: float) -> Anomaly:
    if len(history) < 6:
        return Anomaly(z=0.0, daily_vol=0.0, is_anomaly=False)
    rets = [(b / a - 1) * 100 for a, b in zip(history, history[1:]) if a]
    vol = statistics.pstdev(rets) or 0.01
    z = today_rate / vol
    return Anomaly(z=z, daily_vol=vol, is_anomaly=abs(z) >= Z_THRESHOLD and abs(today_rate) >= MIN_MOVE)


def detect_adjusted(stock: list[tuple[str, float]], index: dict[str, float], today_rate: float,
                    today_index_rate: float) -> Anomaly | None:
    """stock: 오늘 전 (거래일 YYYYMMDD, 종가) 오래된 것부터, index: {거래일: 지수 종가}.
    직전 20거래일(19개 등락) 중 종목·지수가 다 있는 날로 평소 변동폭을 잰다. 5개 미만이면 None."""
    pts = [(d, c, index.get(d)) for d, c in stock[-20:]]
    ex = []
    for (_, c0, i0), (_, c1, i1) in zip(pts, pts[1:]):
        if c0 and i0 and i1:
            ex.append((c1 / c0 - 1) * 100 - (i1 / i0 - 1) * 100)
    if len(ex) < 5:
        return None
    vol = statistics.pstdev(ex) or 0.01
    e = today_rate - today_index_rate
    z = e / vol
    return Anomaly(z=z, daily_vol=vol, is_anomaly=abs(z) >= Z_THRESHOLD and abs(today_rate) >= MIN_MOVE,
                   adjusted=True, excess=e)
