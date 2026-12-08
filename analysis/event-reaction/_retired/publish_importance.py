"""사건 중요도를 **별 1~3개**로 매긴다.

0~100 점수는 쓰지 않는다. 반응 분석이 주는 것은 "평소보다 몇 배 움직였나"(반응 배율)와
그 불확실성이고, 이를 100단계로 나눌 근거가 없다. 별 3단계면 충분하고,
각 단계의 뜻을 말로 설명할 수 있다.

별의 뜻
    ★★★  평소보다 확실히 크게 움직였다.
          신뢰구간 하단이 1을 넘는다 = 구간 전체가 "평소보다 크다" 쪽에 있다.
    ★★   평소보다 크게 움직인 것으로 보이나 확실하지 않다.
          배율은 기준을 넘지만 신뢰구간이 1을 걸친다.
    ★    평소와 다르다고 보기 어렵다.
    (없음) 판정 보류. 표본이 모자라거나 배율을 산출하지 못했다.

임계값은 **잠정**이다. 다중검정 보정을 하지 않았고, 1.5 / 1.2 라는 경계에 이론적 근거가
있는 것이 아니다. 발송 후 사용자 반응으로 다시 봐야 한다.

남은 연결 (여기서 하지 않는다)
    이 스크립트가 매기는 별은 `(지수, 발표유형)` 단위다. 알림이 필요한 것은
    `(사건유형, 섹터)` -> 종목 단위다. 그 사이에 두 가지가 빠져 있다.
      1. 발표 family -> AIR type_code 매핑
      2. 지수 코드 -> 섹터 entity_id, 그리고 섹터 -> 그 시점 소속 종목
    2번은 `instrument_classifications` 가 비어 있어 막혀 있다
    (docs/07-open-items.md A1, A3).

사용:
    python publish_importance.py --profiles <profiles.parquet> --out ./out
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import pandas as pd

RULE_VERSION = "stars-v1"

#: 잠정 임계값
THREE_STAR_MULTIPLE = 1.5   # ★★★ 최소 배율
TWO_STAR_MULTIPLE = 1.2     # ★★ 최소 배율
MIN_EVENTS = 10             # 이보다 적으면 보류

HOLD_STATUSES = {"insufficient_controls", "insufficient_events", "withheld", "held", "pending"}


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def assign_stars(multiple, ci_low, sample_count, estimate_status=None):
    """별 개수를 매긴다. 보류면 None.

    반환: (stars, reason)
    """
    status = (estimate_status or "").strip().lower()
    if status in HOLD_STATUSES:
        return None, f"보류: estimate_status={estimate_status}"
    n = _num(sample_count)
    if n is None or n < MIN_EVENTS:
        return None, f"보류: 유효 발표일 {sample_count}건 < {MIN_EVENTS}건"
    m = _num(multiple)
    if m is None:
        return None, "보류: 반응 배율 없음"
    low = _num(ci_low)
    if low is not None and low > 1.0 and m >= THREE_STAR_MULTIPLE:
        return 3, f"배율 {m:.2f}배, 신뢰구간 하단 {low:.2f} > 1"
    if m >= TWO_STAR_MULTIPLE:
        if low is None:
            return 2, f"배율 {m:.2f}배 (신뢰구간 보류)"
        return 2, f"배율 {m:.2f}배, 신뢰구간 하단 {low:.2f} ≤ 1"
    return 1, f"배율 {m:.2f}배 (평소 수준)"


#: 로컬 분석 parquet의 컬럼명은 Supabase `index_reaction_profiles` 와 다르다.
#: 둘 다 읽을 수 있도록 별칭을 매핑한다. 앞에 있는 것을 먼저 쓴다.
COLUMN_ALIASES = {
    "horizon_days": ["horizon_days", "horizon"],
    "sample_count": ["sample_count", "scored_event_dates", "scored_release_count"],
    "reaction_multiple": ["reaction_multiple",
                          "adjusted_reaction_multiple_median", "reaction_multiple_median"],
    "ci95_low": ["ci95_low",
                 "adjusted_reaction_multiple_ci95_low", "reaction_multiple_ci95_low"],
    "ci95_high": ["ci95_high",
                  "adjusted_reaction_multiple_ci95_high", "reaction_multiple_ci95_high"],
}
#: --metric raw 를 주면 시장조정 전 자체 반응을 쓴다.
RAW_ALIASES = {
    "reaction_multiple": ["paired_raw_reaction_multiple_median", "reaction_multiple_median"],
    "ci95_low": ["reaction_multiple_ci95_low"],
    "ci95_high": ["reaction_multiple_ci95_high"],
}


def normalize_columns(df: pd.DataFrame, metric: str = "adjusted") -> pd.DataFrame:
    """로컬 parquet과 서비스 테이블의 컬럼명 차이를 흡수한다. 원본 컬럼은 그대로 둔다."""
    got = df.copy()
    table = dict(COLUMN_ALIASES)
    if metric == "raw":
        table.update(RAW_ALIASES)
    for target, names in table.items():
        for name in names:
            if name in got.columns:
                got[target] = got[name]
                break
    missing = [c for c in ("reaction_multiple", "sample_count") if c not in got.columns]
    if missing:
        raise SystemExit(
            f"필요한 컬럼을 찾지 못했습니다: {missing}\n"
            f"가진 컬럼: {list(df.columns)}")
    for c in ("ci95_low", "estimate_status", "model_run_id", "cohort", "split", "horizon_days"):
        if c not in got.columns:
            got[c] = None
    return got


def score_frame(df: pd.DataFrame) -> pd.DataFrame:
    """프로필 표에 stars 와 사유를 붙인다."""
    got = df.copy()
    pairs = [assign_stars(r.get("reaction_multiple"), r.get("ci95_low"),
                          r.get("sample_count"), r.get("estimate_status"))
             for _, r in got.iterrows()]
    # None 이 NaN 으로 바뀌어 int() 가 깨지지 않도록 nullable 정수로 담는다
    got["stars"] = pd.array([p[0] for p in pairs], dtype="Int64")
    got["stars_reason"] = [p[1] for p in pairs]
    got["stars_rule_version"] = RULE_VERSION
    return got


def q(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)) or v == "":
        return "null"
    return "'" + str(v).replace("'", "''") + "'"


def build_sql(scored: pd.DataFrame) -> str:
    """air.index_reaction_profiles.stars 를 채운다.

    별은 분석 결과에서 파생된 값이므로 발행 버전(model_run_id)과 함께 갱신한다.
    보류(None)는 NULL로 둔다. 0으로 바꾸지 않는다.
    """
    out = ["-- 사건 중요도 별점", f"-- 규칙: {RULE_VERSION}",
           f"-- 임계값(잠정): ★★★ 배율>={THREE_STAR_MULTIPLE} 및 ci95_low>1, "
           f"★★ 배율>={TWO_STAR_MULTIPLE}, 최소 발표일 {MIN_EVENTS}건",
           "begin;"]
    for _, r in scored.iterrows():
        stars = r["stars"]
        held = stars is None or pd.isna(stars)
        out.append(
            "update air.index_reaction_profiles\n"
            f"   set stars = {'null' if held else int(stars)}\n"
            f" where model_run_id = {q(r.get('model_run_id'))}\n"
            f"   and index_code = {q(r.get('index_code'))}\n"
            f"   and family = {q(r.get('family'))}\n"
            f"   and horizon_days = {int(r.get('horizon_days', 1))}\n"
            f"   and cohort = {q(r.get('cohort'))}\n"
            f"   and split = {q(r.get('split'))};")
    out.append("commit;")
    return "\n\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", required=True, help="반응 프로필 parquet 또는 CSV")
    ap.add_argument("--out", default="./out")
    ap.add_argument("--cohort", default=None, help="이 cohort만 처리 (예: without_other_ecos_in_window)")
    ap.add_argument("--horizon", type=int, default=None, help="이 분석창만 처리 (예: 1)")
    ap.add_argument("--metric", choices=("adjusted", "raw"), default="adjusted",
                    help="시장조정 반응(기본) 또는 자체 반응 중 무엇으로 별을 매길지")
    ap.add_argument("--model-run-id", default=None,
                    help="로컬 parquet에 model_run_id가 없을 때 지정한다 (SQL의 갱신 대상)")
    args = ap.parse_args()

    path = Path(args.profiles)
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    df = normalize_columns(df, args.metric)
    if args.model_run_id:
        df["model_run_id"] = args.model_run_id
    if args.cohort:
        df = df[df["cohort"] == args.cohort]
    if args.horizon is not None:
        df = df[pd.to_numeric(df["horizon_days"], errors="coerce") == args.horizon]
    if df.empty:
        raise SystemExit("조건에 맞는 프로필이 없습니다.")

    scored = score_frame(df)
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scored.to_csv(out / "importance_stars.csv", index=False, encoding="utf-8-sig")
    (out / "importance_service.sql").write_text(build_sql(scored), encoding="utf-8")

    dist = scored["stars"].value_counts(dropna=False).to_dict()
    (out / "importance_manifest.json").write_text(json.dumps({
        "rule_version": RULE_VERSION,
        "thresholds": {"three_star_multiple": THREE_STAR_MULTIPLE,
                       "two_star_multiple": TWO_STAR_MULTIPLE,
                       "min_events": MIN_EVENTS},
        "profiles": int(len(scored)),
        "distribution": {str(k): int(v) for k, v in dist.items()},
        "note": "임계값은 잠정이다. 다중검정 보정을 하지 않았다.",
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"프로필 {len(scored)}건")
    for k, v in dist.items():
        label = "보류" if k is None or pd.isna(k) else "★" * int(k)
        print(f"  {label}: {v}건")
    print("결과:", out / "importance_stars.csv")


if __name__ == "__main__":
    main()
