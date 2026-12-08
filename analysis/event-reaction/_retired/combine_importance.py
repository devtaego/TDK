"""실증 반응 별점과 달력 중요도 별점을 합친다.

두 별점은 다른 것을 재고 있다.

    실증(stars-v1)            업종 지수의 측정된 반응 배율. **업종마다 다르다.**
    달력(calendar-importance) 발표 자체의 정적 우선순위. **family 하나에 값 하나.**

합치기로 정한 규칙 (2026-12-06)
    평균을 쓴다. 달력 별점이 모든 업종에 같은 값이라, 평균은 업종 차이를 절반으로
    누른다. 그것은 받아들인 대가다.

    대용(proxy) 달력 별점은 **평균에 넣지 않는다.** HOUSING 은 한국 원천이 없어
    미국 FHFA 주택가격지수의 별 1개를 빌려 왔고 (국가·기관·방법론이 다르다),
    GNI 는 GDP 별점을 차용했다. 다른 것을 재고 있는 값이라 섞지 않는다.

    실증이 보류면 **달력 단독으로 쓰고, 근거를 남긴다.** 표본 부족으로 보류가
    1,620건 중 903건이다. 보류로 남기면 절반 이상이 알림 우선순위를 못 받는다.

근거 표기 (combined_basis)
    blended         둘의 평균. 2.5 처럼 0.5 단위가 나올 수 있다
    calendar_only   실증 보류 → 달력 단독
    empirical_only  달력이 대용이라 제외 → 실증 단독
    unscored        둘 다 쓸 수 없다. 점수는 NULL (0 이 아니다)

서비스 테이블로 올릴 때
    importance_score 는 numeric 이라 2.5 를 그대로 담는다. 반올림하지 않는다.
    estimate_status 는 blended/empirical_only → 'ready',
    calendar_only → 'research_prior' (측정값이 아니라 사전값이다),
    unscored → 'low_sample' 로 보낸다.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from publish_importance import assign_stars, normalize_columns

RULE_VERSION = "combined-stars-v1"

#: combined_basis -> 서비스 테이블 estimate_status
ESTIMATE_STATUS = {
    "blended": "ready",
    "empirical_only": "ready",
    "calendar_only": "research_prior",
    "unscored": "low_sample",
}


class MissingCalendarStar(Exception):
    """달력 별점이 없다. 추측하지 않고 멈춘다."""


def combine(empirical, calendar, is_proxy):
    """두 별점을 합친다.

    반환: (combined, basis, reason)
    combined 는 float 또는 None. 0.5 단위가 나올 수 있다.
    """
    e = None if empirical is None or pd.isna(empirical) else float(empirical)
    if calendar is None or pd.isna(calendar):
        raise MissingCalendarStar(
            "달력 별점이 없다. calendar-importance-map.json 에 family 를 추가하세요.")
    c = float(calendar)
    proxy = bool(is_proxy)

    if proxy:
        if e is None:
            return None, "unscored", "달력은 대용이라 제외, 실증은 보류"
        return e, "empirical_only", f"달력은 대용이라 제외, 실증 {e:.0f}"
    if e is None:
        return c, "calendar_only", f"실증 보류, 달력 {c:.0f} 단독"
    return (e + c) / 2, "blended", f"실증 {e:.0f} 과 달력 {c:.0f} 의 평균"


def combine_frame(df: pd.DataFrame, metric: str = "adjusted") -> pd.DataFrame:
    """프로필 표에 실증 별점·결합 별점·근거를 붙인다.

    입력은 `apply_calendar_importance.py` 가 달력 컬럼을 붙인 프로필 parquet 이다.
    """
    got = normalize_columns(df, metric)
    for need in ("importance_stars", "importance_is_proxy"):
        if need not in got.columns:
            raise SystemExit(
                f"달력 중요도 컬럼이 없습니다: {need}\n"
                f"shared/ecos/apply_calendar_importance.py 를 먼저 돌리세요.")

    empirical = [assign_stars(r.get("reaction_multiple"), r.get("ci95_low"),
                              r.get("sample_count"), r.get("estimate_status"))
                 for _, r in got.iterrows()]
    got["empirical_stars"] = pd.array([p[0] for p in empirical], dtype="Int64")
    got["empirical_reason"] = [p[1] for p in empirical]

    rows = [combine(e[0], r.get("importance_stars"), r.get("importance_is_proxy"))
            for e, (_, r) in zip(empirical, got.iterrows())]
    got["combined_stars"] = [r[0] for r in rows]
    got["combined_basis"] = [r[1] for r in rows]
    got["combined_reason"] = [r[2] for r in rows]
    got["combined_rule_version"] = RULE_VERSION
    got["service_estimate_status"] = [ESTIMATE_STATUS[r[1]] for r in rows]
    return got


def summarize(df: pd.DataFrame) -> dict:
    counts = df["combined_basis"].value_counts().to_dict()
    stars = {str(k): int(v) for k, v in
             df["combined_stars"].value_counts(dropna=False).sort_index().items()}
    return {
        "rule_version": RULE_VERSION,
        "rows": int(len(df)),
        "by_basis": {k: int(v) for k, v in counts.items()},
        "by_combined_stars": stars,
        "empirical_held": int(df["empirical_stars"].isna().sum()),
        "proxy_rows": int(df["importance_is_proxy"].fillna(False).astype(bool).sum()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", type=Path, required=True,
                    help="달력 중요도가 붙은 프로필 parquet")
    ap.add_argument("--out", type=Path, default=Path("./out"))
    ap.add_argument("--metric", choices=("adjusted", "raw"), default="adjusted")
    args = ap.parse_args()

    df = pd.read_parquet(args.profiles)
    scored = combine_frame(df, args.metric)
    args.out.mkdir(parents=True, exist_ok=True)
    scored.to_csv(args.out / "combined_importance.csv", index=False, encoding="utf-8-sig")
    report = summarize(scored)
    (args.out / "combined_importance_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"행 {report['rows']:,}")
    print("  근거별:", ", ".join(f"{k} {v:,}" for k, v in sorted(report["by_basis"].items())))
    print("  결합 별점별:", ", ".join(f"{k} {v:,}" for k, v in report["by_combined_stars"].items()))
    print("결과:", args.out / "combined_importance.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
