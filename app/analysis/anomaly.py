"""이상 변동 감지 (키바 자체 판정).

정본은 데이터팀 판정(흐름 5 종가·흐름 6 장중, air.anomaly_signals)이다. 이 규칙은 팀이 아직 판정하지 않은 종목에만
쓴다 (장중에도, 2026-12-09 사용자 결정). "자체 판정" 은 화면(제목·표시 문구, data.source='local')에만 밝히고
음성으로는 말하지 않는다 (12-08 사용자 결정).

규칙 1 (detect_beta): 데이터팀이 올린 β·평소 변동폭(air.intraday_baselines, 코스피 보통주 757종목)이 있으면 이것으로
  ε = ln(1+종목 등락) − β·ln(1+지수 등락),  z = (ε − 60일 중앙값) ÷ 60일 변동폭(1.4826×MAD),  |z| ≥ 3.5 이고 등락 3% 이상
  팀 종가 판정(흐름 5)의 근사다. 팀은 지난 120일을 날짜별 β 로 다시 계산한다

규칙 2 (detect_adjusted, 2026-12-08 사용자 결정), β 가 없는 종목: 시장 지수 등락을 뺀 초과 등락으로 본다 (β=1)
  e = 종목 등락률 − 그 종목 시장 지수(코스피/코스닥) 등락률
  평소 변동폭 = 직전 20거래일 e 의 모표준편차,  |종목 등락률| ≥ 3% 이고 |e| ÷ 평소 변동폭 ≥ 2.5
  지수 일봉을 못 받으면 지수를 빼지 않은 같은 규칙(detect)으로 대신하고 adjusted=False 로 남긴다

근거 (과거 시세 2022-01 ~ 2026-12, 보통주 2,682종목): 지수를 빼면 종목당 월 0.73회, 종목 10% 이상이 한꺼번에
울린 날에 몰린 알림 5%. 장중에 쓰면 월 2.3회·58% 가 시장 급변일에 몰린다 (알림은 여러 종목을 묶고 하루 상한을 둔다).
자세한 표: 프로젝트 문서 '자체이상변동_빈도점검_2026-12-08', 스크립트 dev-handoff/analysis/app-local-anomaly
"""
import math
import statistics
from dataclasses import dataclass

Z_THRESHOLD = 2.5  # 평소의 2.5배 이상이면 '이상 변동'
TEAM_THRESHOLD = 3.5  # 데이터팀 종가 판정 기준(k_on)
MIN_MOVE = 3.0  # 변동성이 아주 낮은 종목이 1%만 움직여도 울리는 걸 막는 최소 등락률(%)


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


def detect_beta(base: dict, today_rate: float, today_index_rate: float) -> Anomaly:
    """base: supabase.anomaly_baseline (beta, sigma_daily, daily_median). 등락률은 %."""
    e = math.log1p(today_rate / 100) - base["beta"] * math.log1p(today_index_rate / 100)
    z = (e - base["daily_median"]) / base["sigma_daily"]
    return Anomaly(z=z, daily_vol=base["sigma_daily"] * 100, adjusted=True, excess=e * 100,
                   is_anomaly=abs(z) >= TEAM_THRESHOLD and abs(today_rate) >= MIN_MOVE)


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
