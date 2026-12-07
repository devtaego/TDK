"""Offline, descriptive daily event study. Sources are opened read-only.

Morning releases only in v1: no assumptions about the exact opening auction
are needed to select the first subsequent daily close. No stars or causal
effects are published by this exploratory pipeline.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def resolve_path(value: str, base: Path) -> Path:
    """설정값의 경로를 푼다. ${AIR_DATA_ROOT} 같은 환경변수를 펼치고, ~를 홈으로 바꾸고,
    그래도 상대경로면 설정 파일 위치 기준으로 푼다. 저장소에 절대경로를 적지 않기 위한 장치다."""
    expanded = os.path.expanduser(os.path.expandvars(str(value)))
    if "$" in expanded:
        raise SystemExit(
            f"경로에 펼쳐지지 않은 환경변수가 있습니다: {value}\n"
            f"AIR_DATA_ROOT / AIR_EVIDENCE_ROOT 를 설정하세요.")
    path = Path(expanded)
    return path.resolve() if path.is_absolute() else (base / path).resolve()
KST = timezone(timedelta(hours=9))
LABELS = {"CPI": "CPI", "GDP": "GDP 속보", "TRADE": "수출입 최초", "RATE": "기준금리"}
ROLES = {"CPI": "headline_release", "GDP": "advance_release",
         "TRADE": "initial_monthly_release", "RATE": "policy_decision"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def select_releases(payload, config):
    rows, excluded, seen = [], [], set()
    for source in payload["rows"]:
        actual_hash = hashlib.sha256(canonical({k: v for k, v in source.items() if k != "record_hash"}).encode()).hexdigest()
        if actual_hash != source["record_hash"]:
            raise ValueError("Release record hash mismatch: " + source["release_key"])
        family = source["family"]
        if family not in config["families"] or source["release_role"] != ROLES.get(family):
            excluded.append({"release_key": source["release_key"], "family": family, "reason": "outside_initial_release_scope"})
            continue
        if not source["eligible_for_primary_release_window"] or not source.get("release_at_kst"):
            excluded.append({"release_key": source["release_key"], "family": family, "reason": "unconfirmed_clock"})
            continue
        stamp = datetime.fromisoformat(source["release_at_kst"])
        if stamp.utcoffset() != timedelta(hours=9):
            raise ValueError("Release must have explicit KST offset")
        if stamp != datetime.fromisoformat(source["release_at_utc"]):
            raise ValueError("UTC/KST mismatch")
        if not config["archive_start"] <= stamp.date().isoformat() <= config["archive_end"]:
            raise ValueError("Release outside configured analysis archive")
        if stamp.time() >= time(12):
            raise ValueError("v1 only maps verified morning releases; an explicit session calendar is needed for later clocks")
        is_proxy = source["time_kind"] == "yonhap_first_bulletin_proxy"
        if family == "RATE":
            if not is_proxy or source["verification_status"] != "verified_yonhap_publication_proxy":
                raise ValueError("Rate clock must remain the declared Yonhap proxy")
        elif source["verification_status"] != "confirmed_official_minute" or is_proxy:
            raise ValueError("Unverified official release clock")
        if source["release_key"] in seen:
            raise ValueError("Duplicate release key")
        seen.add(source["release_key"])
        rows.append({
            "release_key": source["release_key"], "document_id": source["document_id"],
            "family": family, "period_key": source["period_key"], "release_stage": source["release_stage"],
            "release_at_kst": stamp.isoformat(), "release_at_utc": source["release_at_utc"],
            "release_date": stamp.date().isoformat(), "release_clock": stamp.strftime("%H:%M:%S"),
            "board_date": source["board_date"], "time_kind": source["time_kind"],
            "time_precision": source["time_precision"], "is_proxy_clock": is_proxy,
            "verification_status": source["verification_status"],
            "first_public_posting_proven": source["first_public_posting_proven"],
            "source_url": source["canonical_url"], "source_record_hash": source["record_hash"],
        })
    rows.sort(key=lambda r: (r["release_date"], r["release_at_kst"], r["release_key"]))
    counts = Counter(r["family"] for r in rows)
    if dict(counts) != config["expected_release_counts"]:
        raise ValueError(f"Release coverage changed; review config before expanding: {dict(counts)}")
    return rows, excluded


def validate_prices(frame, code):
    required = {"index_code", "date", "open", "high", "low", "close", "volume", "price_scale", "source", "observed_at"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Missing columns in {code}: {required - set(frame.columns)}")
    frame = frame.copy().sort_values("date").reset_index(drop=True)
    frame["date"] = pd.to_datetime(frame["date"])
    if frame.empty or set(frame["index_code"]) != {code} or frame["date"].duplicated().any():
        raise ValueError("Empty, wrong-code or duplicate-date price input: " + code)
    if (frame["date"] != frame["date"].dt.normalize()).any() or (frame["date"].dt.dayofweek >= 5).any():
        raise ValueError("Non-daily or weekend observation: " + code)
    values = frame[["open", "high", "low", "close", "volume", "price_scale"]].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values[:, :4] <= 0).any() or (values[:, 4] < 0).any():
        raise ValueError("Invalid price/volume: " + code)
    if frame["price_scale"].nunique() != 1 or frame["price_scale"].iloc[0] <= 0:
        raise ValueError("Changing or invalid price scale: " + code)
    if ((frame["low"] > frame[["open", "close"]].min(axis=1)) |
        (frame["high"] < frame[["open", "close"]].max(axis=1)) |
        (frame["high"] < frame["low"])).any():
        raise ValueError("Inconsistent OHLC: " + code)
    return frame


def map_releases(releases, calendar):
    mapped = []
    for source in releases:
        row = dict(source)
        day = pd.Timestamp(row["release_date"])
        index = int(calendar.searchsorted(day))
        if index == len(calendar) or index == 0 or day < calendar[0]:
            raise ValueError("Insufficient calendar coverage for " + row["release_key"])
        row.update(event_index=index, event_date=calendar[index].date().isoformat(),
                   released_on_nontrading_day=day != calendar[index],
                   mapping_rule="verified_morning_to_first_observed_trading_session")
        mapped.append(row)
    return mapped


def forward_return(close, horizon):
    result = np.full(len(close), np.nan)
    # At i, the window is previous close -> close[i+horizon-1].
    stop = len(close) - horizon + 1
    result[1:stop] = close[horizon:len(close)] / close[:len(close)-horizon] - 1
    return result


def control_indices(event_index, horizon, calendar, pre_vol, forbidden, config):
    if event_index + horizon > len(calendar):
        return np.array([], dtype=int)
    if not np.isfinite(pre_vol[event_index]) or pre_vol[event_index] <= 0:
        return np.array([], dtype=int)
    start = max(1, event_index - config["control_lookback_sessions"])
    candidates = np.arange(start, event_index - horizon + 1, dtype=int)
    if not len(candidates):
        return candidates
    keep = (calendar[candidates] >= pd.Timestamp(config["archive_start"])) & (
        calendar[candidates].dayofweek == calendar[event_index].dayofweek)
    # A long holiday close-to-close interval is not a normal weekday interval.
    gaps = (calendar[candidates] - calendar[candidates-1]).days
    keep &= gaps == (calendar[event_index] - calendar[event_index-1]).days
    total_gaps = (calendar[candidates+horizon-1] - calendar[candidates-1]).days
    keep &= total_gaps == (calendar[event_index+horizon-1] - calendar[event_index-1]).days
    ratio = pre_vol[candidates] / pre_vol[event_index]
    low, high = config["control_volatility_ratio_bounds"]
    keep &= np.isfinite(ratio) & (ratio >= low) & (ratio <= high)
    # Exclude every session touched by an event's primary or secondary window.
    for step in range(horizon):
        keep &= ~np.isin(candidates + step, forbidden)
    candidates = candidates[keep]
    if len(candidates):
        distance = np.abs(np.log(pre_vol[candidates] / pre_vol[event_index]))
        order = np.lexsort((-candidates, distance))
        candidates = candidates[order[:config["control_maximum"]]]
    return np.sort(candidates)


def measure(frame, events, config):
    calendar = pd.DatetimeIndex(frame["date"])
    close = frame["close"].to_numpy(dtype=float)
    volume = frame["volume"].to_numpy(dtype=float)
    r1 = forward_return(close, 1)
    # Volatility strictly available at the preceding close, including its return.
    pre_vol = pd.Series(r1).shift(1).rolling(config["pre_event_volatility_sessions"],
        min_periods=config["pre_event_volatility_sessions"]).std(ddof=1).to_numpy()
    forbidden = np.array(sorted({r["event_index"] + step for r in events
        for step in range(max(config["horizons"])) if r["event_index"] + step < len(calendar)}))
    observations, control_rows = [], []
    for horizon in config["horizons"]:
        returns = forward_return(close, horizon)
        window_volume = np.full(len(close), np.nan)
        for i in range(len(close)-horizon+1):
            window_volume[i] = volume[i:i+horizon].sum()
        for event in events:
            i = event["event_index"]
            end = i + horizon - 1
            ctrl = control_indices(i, horizon, calendar, pre_vol, forbidden, config)
            ctrl = ctrl[np.isfinite(returns[ctrl])]
            baseline = float(np.median(np.abs(returns[ctrl]))) if len(ctrl) else None
            volume_base = float(np.median(window_volume[ctrl])) if len(ctrl) else None
            reasons = []
            if end >= len(calendar): reasons.append("window_not_complete")
            if len(ctrl) < config["control_minimum"]: reasons.append("insufficient_past_controls")
            if baseline is None or baseline <= 1e-12: reasons.append("zero_or_missing_control_baseline")
            overlaps = [r["release_key"] for r in events if r["release_key"] != event["release_key"]
                        and i <= r["event_index"] <= end]
            raw_return = float(returns[i]) if np.isfinite(returns[i]) else None
            ratio = abs(raw_return) / baseline if not reasons else None
            observations.append({
                "release_key": event["release_key"], "family": event["family"],
                "event_date": event["event_date"], "release_date": event["release_date"],
                "release_at_kst": event["release_at_kst"], "is_proxy_clock": event["is_proxy_clock"],
                "released_on_nontrading_day": event["released_on_nontrading_day"],
                "index_code": str(frame["index_code"].iloc[0]), "horizon": horizon,
                "window_start_close_date": calendar[i-1].date().isoformat(),
                "window_end_close_date": calendar[end].date().isoformat() if end < len(calendar) else None,
                "previous_close_gap_calendar_days": int((calendar[i]-calendar[i-1]).days),
                "return": raw_return, "absolute_return": abs(raw_return) if raw_return is not None else None,
                "pre_event_daily_volatility": float(pre_vol[i]) if np.isfinite(pre_vol[i]) else None,
                "control_count": len(ctrl), "control_absolute_return_median": baseline,
                "reaction_multiple": ratio,
                "volume_multiple": float(window_volume[i]/volume_base) if ratio is not None and volume_base and volume_base > 0 else None,
                "other_priority_release_keys": json.dumps(overlaps), "priority_overlap_count": len(overlaps),
                "score_status": "measured" if not reasons else ";".join(reasons),
                "split": "validation" if event["event_date"] >= config["validation_start"] else "training",
            })
            for j in ctrl:
                control_rows.append({"release_key": event["release_key"],
                    "index_code": str(frame["index_code"].iloc[0]), "horizon": horizon,
                    "control_start_date": calendar[j].date().isoformat(),
                    "control_end_date": calendar[j+horizon-1].date().isoformat(),
                    "return": float(returns[j]), "pre_window_volatility": float(pre_vol[j])})
    return observations, control_rows


def block_interval(values, config, key):
    values = np.asarray(values, dtype=float)
    if len(values) < config["interval_minimum_events"]:
        return None, None
    seed = config["seed"] + int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    n = len(values)
    length = min(config["bootstrap_block_events"], n)
    starts = rng.integers(0, n, size=(config["bootstrap_replicates"], int(np.ceil(n/length))))
    positions = (starts[:, :, None] + np.arange(length)) % n
    samples = values[positions.reshape(len(starts), -1)[:, :n]]
    low, high = np.quantile(np.median(samples, axis=1), [.025, .975])
    return float(low), float(high)


def summarize(observations, config):
    frame = pd.DataFrame(observations).sort_values(["event_date", "release_key"])
    profiles = []
    for (code, family, horizon), group in frame.groupby(["index_code", "family", "horizon"], sort=True):
        for subset in ("all_priority_events", "without_other_priority_in_window"):
            sample = group if subset == "all_priority_events" else group[group["priority_overlap_count"] == 0]
            for split in ("pooled", "training", "validation"):
                selected = sample if split == "pooled" else sample[sample["split"] == split]
                valid = selected[selected["reaction_multiple"].notna()]
                if valid["event_date"].duplicated().any():
                    raise ValueError("Bootstrap unit must be distinct event dates")
                values = valid["reaction_multiple"].to_numpy(dtype=float)
                point = float(np.median(values)) if len(values) else None
                lo, hi = block_interval(values, config, f"{code}:{family}:{horizon}:{subset}:{split}")
                raw = selected["return"].dropna()
                profiles.append({"index_code": code, "index_name": config["indices"][code]["name"],
                    "level": config["indices"][code]["level"], "family": family,
                    "horizon": int(horizon), "is_primary": horizon == config["primary_horizon"],
                    "subset": subset, "split": split, "release_count": len(selected),
                    "distinct_event_dates": int(selected["event_date"].nunique()),
                    "scored_release_count": len(valid), "unscored_release_count": len(selected)-len(valid),
                    "overlap_release_count": int((selected["priority_overlap_count"] > 0).sum()),
                    "reaction_multiple_median": point, "reaction_multiple_ci95_low": lo,
                    "reaction_multiple_ci95_high": hi,
                    "absolute_return_median": float(raw.abs().median()) if len(raw) else None,
                    "signed_return_median": float(raw.median()) if len(raw) else None,
                    "positive_return_share": float((raw > 0).mean()) if len(raw) else None,
                    "volume_multiple_median": float(valid["volume_multiple"].median()) if valid["volume_multiple"].notna().any() else None,
                    "estimate_status": "exploratory_interval_available" if lo is not None else "insufficient_events_for_interval",
                    "stars": None, "grade_status": "not_calibrated_or_validated",
                })
    return profiles


def save_parquet(connection, path, rows):
    connection.register("output_rows", pd.DataFrame(rows))
    destination = str(path).replace("'", "''")
    connection.execute(f"COPY output_rows TO '{destination}' (FORMAT PARQUET)")
    connection.unregister("output_rows")


def format_result(profile):
    point = profile["reaction_multiple_median"]
    low, high = profile["reaction_multiple_ci95_low"], profile["reaction_multiple_ci95_high"]
    value = f"{point:.2f}배" if point is not None else "산출 보류"
    interval = f"{low:.2f}–{high:.2f}" if low is not None else "표본 부족"
    return value, interval


def report_markdown(profiles, manifest):
    lines = ["# AIR 4개 지표의 일봉 반응 파일럿", "",
        "로컬 Parquet만 읽어 계산한 탐색 결과다. 발표 직후 반응이나 인과효과를 뜻하지 않는다. 중요도 별점은 아직 산정하지 않았다.", "",
        "## 입력과 범위", "", f"- 원본 폴더: `{manifest['index_directory']}`",
        f"- 발표 창: {manifest['archive_start']}~{manifest['archive_end']}, 총 {manifest['release_count']}회.",
        "- CPI 60회, GDP 속보 20회, 수출입 최초 59회, 금리 결정 40회. 수출입 2026년 7월 최초 자료는 미확보이며 후속 상세 보고서로 대체하지 않았다.",
        "- 금리는 연합뉴스 1보 송고 대용시각을 그대로 구분한다. 공식 배포시각·시장 최초 인지시각으로 해석하지 않는다.",
        "- 시장지수 001·101만 로컬에 있다. 업종지수·과거 업종분류는 미확보이며 개별 종목 일봉을 공식 업종지수로 대체하지 않았다.", "",
        "## 고정 분석 규칙", "",
        "- 이번 179회는 모두 정오 이전 공개다. 실제 지수 일봉 날짜 중 공개일 이상인 첫 거래일을 T로 연결했다. 휴장일은 다음 관측 거래일로 이동한다. 게시판 날짜와 통계 대상 기간은 거래일 매핑에 쓰지 않는다.",
        "- 주 분석: T−1 종가→T 종가. 보조 분석: T−1 종가→T+1 종가의 복리 누적 수익률. 장중 금리 결정의 1일 수익률에는 발표 전 움직임도 들어간다.",
        "- 반응 배율: 회차별 절대 수익률 / 해당 회차 비교일의 절대 수익률 중앙값. 이후 회차별 배율의 중앙값을 집계한다. 1배가 평소 수준이다.",
        "- 비교일은 발표 이전 최대 504거래일 중 같은 요일·직전 종가 이후 같은 달력 일수, 직전 20거래일 변동성이 사건 직전의 0.5~2배인 날에서 가까운 순으로 최대 40개를 선택한다. 긴 연휴 직후를 평일 하루와 직접 비교하지 않는다. 비교 구간의 끝도 발표 거래일 이전이다.",
        "- 비교일은 발표 이력 확보 시작일 이후로 제한하고, 알려진 4개 지표의 T·T+1을 포함한 구간을 제외한다. 20개 미만이거나 기준 절대수익률이 0이면 배율을 산출하지 않는다. 이 경우에도 실제 수익률은 보존한다.",
        "- 95% 구간은 발표일 순서의 연속 3회 블록 부트스트랩 4,000회로 계산한다. 유효 발표가 10회 미만이면 구간을 보류한다. 이 수치는 파일럿 운영 규칙이며 보편적인 충분 표본 기준은 아니다.",
        f"- 기간 분할: {manifest['archive_start']}~2024-12-04 / 2024-12-05~{manifest['archive_end']}. 등급 경계나 예측모형을 학습한 결과는 아니다.",
        "- 공통 거시 반응을 보존하기 위해 지수 자체 수익률을 사용한다. 시장조정 종목·업종 잔차는 이번 단계에서 추정하지 않았다.", "",
        "## 1거래일 반응: 전체 기간", "",
        "| 대상 | 발표 | 배율 산출/회차 | 반응 배율 중앙값 | 탐색적 95% 구간 | 전체 회차 절대 등락률 중앙값 | 다른 대상 발표와 같은 날 |",
        "|---|---|---:|---:|---|---:|---:|"]
    primary = [p for p in profiles if p["is_primary"] and p["split"] == "pooled" and p["subset"] == "all_priority_events"]
    for p in primary:
        value, interval = format_result(p)
        lines.append(f"| {p['index_name']} | {LABELS[p['family']]} | {p['scored_release_count']}/{p['release_count']} | {value} | {interval} | {p['absolute_return_median']*100:.2f}% | {p['overlap_release_count']} |")
    lines += ["", "구간이 1배를 포함하면 이 자료만으로 평소보다 반응이 크다고 판단하기 어렵다. 1배를 넘더라도 다른 뉴스의 영향을 분리하거나 다중검정을 통과한 인과효과를 의미하지 않는다. 배율은 비교일이 충분한 회차만, 절대 등락률은 전체 회차를 집계하므로 두 열의 표본이 다를 수 있다.", "",
        "## 기간 분할과 다른 대상 발표 제외 점검", "",
        "| 대상 | 발표 | 앞 기간 배율 (유효 회차) | 뒤 기간 배율 (유효 회차) | 다른 대상 발표 없는 날 배율 (유효 회차) |", "|---|---|---|---|---|"]
    lookup = {(p['index_code'], p['family'], p['horizon'], p['subset'], p['split']): p for p in profiles}
    for p in primary:
        key = (p['index_code'], p['family'], p['horizon'])
        cells = []
        for subset, split in [('all_priority_events', 'training'), ('all_priority_events', 'validation'), ('without_other_priority_in_window', 'pooled')]:
            q = lookup[key + (subset, split)]
            value, _ = format_result(q)
            cells.append(f"{value} ({q['scored_release_count']})")
        lines.append(f"| {p['index_name']} | {LABELS[p['family']]} | " + " | ".join(cells) + " |")
    lines += ["", "## 분석의 한계와 다음 단계", "",
        "- ‘다른 대상 발표 없는 날’은 이 네 지표 사이의 중복만 제외했다는 뜻이다. 미국 발표, 기업 실적, 지정학·정책 뉴스까지 통제한 표본은 아니다.",
        "- 휴장일 발표의 다음 거래일 수익률에는 휴장 중 다른 정보가 포함된다. 종목으로 확장할 때는 거래정지·신규상장·수정주가·당시 업종분류·상장폐지를 별도로 처리해야 한다.",
        "- 일 거래량 배율은 원자료의 단위가 고정된 상태에서만 해석한다. 거래대금은 분석에 쓰지 않았다. 일중 실현변동성과 반응 지속 시간은 산출하지 않았다.",
        "- 부트스트랩은 회차별 비교 기준값을 고정하고 발표 표본을 재추출한다. 비교일 기준값 추정의 불확실성과 비교일 재사용에 따른 의존성을 모두 반영한 구간은 아니다.",
        "- 컨센서스가 없어 예상 대비 서프라이즈, 상승·하락의 경제적 원인, 다음 발표의 방향은 추정하지 않는다.",
        "- 이번에는 발표일 반응을 관측하고 구간을 비교했다. 별점·유의성 확정에는 등급 기준, 다중검정, 안정성·후속기간 검증이 추가로 필요하다.",
        "- 업종지수 파일이 제공되면 동일 엔진에 등록한다. 업종 근거가 부족한 상태에서 개별 종목에 업종 점수를 붙이지 않는다.", "",
        "## 재현과 산출물", "",
        "`python air-reaction/analyze_daily.py`로 오프라인 재실행한다. 원본 파일은 읽기만 하고 결과는 AIR 폴더에 저장한다.", "",
        "- `release_inputs.parquet`: 발표 원정보, T 매핑, 출처·시각 종류.",
        "- `event_daily_reactions.parquet`: 회차·지수·분석 구간별 관측 반응과 산출 보류 사유.",
        "- `matched_controls.parquet`: 각 회차의 실제 비교일·수익률.",
        "- `profiles.json` / `profiles.parquet`: 전체·기간 분할·다른 대상 발표 제외 집계.",
        "- `manifest.json`: 입력 해시·범위·정책·검증 수량.", ""]
    return "\n".join(lines)


def run(config_path):
    config_path = Path(config_path).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    release_path = resolve_path(config["release_file"], config_path.parent)
    index_dir = resolve_path(config["index_directory"], config_path.parent)
    out = (config_path.parent / config["output_directory"]).resolve()
    if not out.is_relative_to(HERE):
        raise ValueError("Outputs must stay in the AIR analysis directory")
    payload = json.loads(release_path.read_text(encoding="utf-8"))
    releases, excluded = select_releases(payload, config)
    frames, source_info = {}, []
    with duckdb.connect() as connection:
        for code, info in config["indices"].items():
            path = index_dir / (code + ".parquet")
            frame = connection.execute("SELECT * FROM read_parquet(?)", [str(path)]).df()
            frame = validate_prices(frame, code)
            if frame["date"].max().date().isoformat() < config["archive_end"]:
                raise ValueError("Index history stops before the analysis archive ends: " + code)
            # Never consume prices beyond the fixed analysis cutoff.
            frames[code] = frame[frame["date"] <= pd.Timestamp(config["archive_end"])].reset_index(drop=True)
            source_info.append({"code": code, **info, "path": str(path), "sha256": file_hash(path),
                "rows": len(frame), "min_date": frame["date"].min().date().isoformat(),
                "max_date": frame["date"].max().date().isoformat(),
                "price_scale": int(frame["price_scale"].iloc[0]),
                "source": sorted(set(frame["source"])),
                "source_observed_at": frame["observed_at"].max().isoformat()})
        calendar = pd.DatetimeIndex(next(iter(frames.values()))["date"])
        for frame in frames.values():
            if not calendar.equals(pd.DatetimeIndex(frame["date"])):
                raise ValueError("Market index session calendars disagree; resolve missing bars first")
        mapped = map_releases(releases, calendar)
        observations, controls = [], []
        for frame in frames.values():
            obs, ctrl = measure(frame, mapped, config)
            observations.extend(obs)
            controls.extend(ctrl)
        profiles = summarize(observations, config)
        manifest = {"rule_version": config["rule_version"], "generated_at": datetime.now(KST).isoformat(),
            "archive_start": config["archive_start"], "archive_end": config["archive_end"],
            "index_directory": str(index_dir), "config": config,
            "config_sha256": file_hash(config_path), "release_source_path": str(release_path),
            "analysis_script_sha256": file_hash(Path(__file__)),
            "package_versions": {"numpy": np.__version__, "pandas": pd.__version__, "duckdb": duckdb.__version__},
            "release_source_sha256": file_hash(release_path), "price_sources": source_info,
            "release_count": len(mapped), "release_counts": dict(Counter(r["family"] for r in mapped)),
            "proxy_clock_count": sum(r["is_proxy_clock"] for r in mapped),
            "nontrading_release_count": sum(r["released_on_nontrading_day"] for r in mapped),
            "excluded_source_records": excluded,
            "missing_initial_trade_periods": config["missing_initial_trade_periods"],
            "observation_count": len(observations), "matched_control_rows": len(controls),
            "profile_count": len(profiles), "score_status_counts": dict(Counter(o["score_status"] for o in observations)),
            "sector_status": "local_sector_index_files_not_found",
            "stars_status": "not_calibrated_or_validated", "network_requests": 0,
            "verification": {"release_hashes": "passed", "price_ohlc_and_uniqueness": "passed",
                "shared_market_calendar": "passed", "source_files_unchanged": "passed"}}
        for source in source_info:
            if file_hash(source["path"]) != source["sha256"]:
                raise ValueError("Price source changed during analysis")
        if file_hash(release_path) != manifest["release_source_sha256"]:
            raise ValueError("Release source changed during analysis")
        out.mkdir(parents=True, exist_ok=True)
        save_parquet(connection, out / "release_inputs.parquet", mapped)
        save_parquet(connection, out / "event_daily_reactions.parquet", observations)
        save_parquet(connection, out / "matched_controls.parquet", controls)
        save_parquet(connection, out / "profiles.parquet", profiles)
        write_json(out / "profiles.json", profiles)
        write_json(out / "manifest.json", manifest)
        (out / "report.md").write_text(report_markdown(profiles, manifest), encoding="utf-8")
    print(json.dumps({"output": str(out), "release_count": len(mapped),
        "observations": len(observations), "profiles": len(profiles),
        "score_status_counts": manifest["score_status_counts"]}, ensure_ascii=False))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(HERE / "config.json"))
    run(parser.parse_args().config)
