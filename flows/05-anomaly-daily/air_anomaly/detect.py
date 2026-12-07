"""AIR 시세 알림 감지 코어: 초과수익률, 로버스트 Z(NaN 대응), 방향별 히스테리시스."""
from __future__ import annotations

import math
import warnings

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

MAD_SCALE = 1.4826


def load_close(path) -> pd.Series:
    """일봉 parquet에서 종가 시계열(날짜 인덱스)을 읽는다. 날짜 중복은 마지막 값, 0 이하는 제외."""
    df = pd.read_parquet(path, columns=["date", "close"])
    s = pd.Series(df["close"].astype(float).to_numpy(), index=pd.to_datetime(df["date"]))
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s[s > 0]


def min_valid(window: int, ratio: float) -> int:
    """기준선 창에서 유효한 값이 최소 이만큼 있어야 판정한다 (최소 이력 기준)."""
    return max(2, math.ceil(ratio * window))


def robust_z_detail(eps_judge, eps_base, window: int, min_valid_count: int):
    """robust_z_masked와 같은 계산. z와 함께 판정 근거를 돌려준다.

    반환: (z, baseline_median, baseline_scale, baseline_count)
    네 배열 모두 eps_judge와 길이가 같다.
    기준선 값은 창이 만들어진 날이면 z가 NaN이어도 채운다 (보류 사유를 읽을 수 있게).

    t의 z = (판정값 eps_judge[t] - 기준 중앙값) / (1.4826 × 기준 MAD).

    - 기준선은 eps_base[t-window : t] 만 쓴다 (t 이전 데이터만, 미래 정보 차단).
    - eps_base의 NaN은 기준선에서 빠진다. 유효 값이 min_valid_count보다 적으면 판정 보류(NaN).
    - eps_judge[t]가 NaN이면 판정 보류. 판정값은 기준선과 별도이므로 점프일을 판정에 남길 수 있다.
    - MAD가 0이면 판정 보류.
    """
    eps_judge = np.asarray(eps_judge, dtype=float)
    eps_base = np.asarray(eps_base, dtype=float)
    n = len(eps_judge)
    z = np.full(n, np.nan)
    med_out = np.full(n, np.nan)
    sigma_out = np.full(n, np.nan)
    cnt_out = np.zeros(n, dtype=int)
    if window < 2 or n <= window:
        return z, med_out, sigma_out, cnt_out
    past = sliding_window_view(eps_base, window)[:-1]  # 행 j = eps_base[j:j+window], 대상 t = j + window
    cnt = np.sum(~np.isnan(past), axis=1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        med = np.nanmedian(past, axis=1)
        mad = np.nanmedian(np.abs(past - med[:, None]), axis=1)
    sigma = MAD_SCALE * mad
    t = np.arange(window, n)
    med_out[t] = med
    sigma_out[t] = sigma
    cnt_out[t] = cnt
    cur = eps_judge[t]
    ok = (cnt >= min_valid_count) & (sigma > 0) & ~np.isnan(cur)
    z[t[ok]] = (cur[ok] - med[ok]) / sigma[ok]
    return z, med_out, sigma_out, cnt_out


def robust_z_masked(eps_judge, eps_base, window: int, min_valid_count: int) -> np.ndarray:
    """z 배열만 필요할 때 쓰는 얇은 래퍼. 계산은 robust_z_detail과 같다."""
    return robust_z_detail(eps_judge, eps_base, window, min_valid_count)[0]


def robust_z(eps: np.ndarray, window: int) -> np.ndarray:
    """NaN이 없는 시계열용 단순 버전 (기준선과 판정값이 같고, 창이 꽉 차야 판정)."""
    return robust_z_masked(eps, eps, window, window)


def detect_alerts(z: np.ndarray, k_on: float, k_off: float, cooldown: int = 0):
    """방향별 히스테리시스.

    ARMED 상태에서 방향 z >= k_on 이면 알림을 내고 TRIGGERED로 바꾼다.
    방향 z < k_off 가 되면 ARMED로 복귀한다. 알림 뒤 cooldown 거래일 동안은 재알림하지 않는다.
    z가 NaN인 날은 상태를 바꾸지 않는다.
    """
    if not k_off < k_on:
        raise ValueError("k_off는 k_on보다 작아야 합니다.")
    n = len(z)
    out = {}
    for sign in (1, -1):
        fired = np.zeros(n, dtype=bool)
        armed = True
        last = None
        for t in range(n):
            v = z[t]
            if np.isnan(v):
                continue
            x = sign * v
            if armed:
                if x >= k_on and (last is None or t - last > cooldown):
                    fired[t] = True
                    armed = False
                    last = t
            elif x < k_off:
                armed = True
        out[sign] = fired
    return out[1], out[-1]
