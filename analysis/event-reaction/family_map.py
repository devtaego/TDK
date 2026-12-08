"""발표 family -> AIR type_code 매핑을 읽고 검증한다.

왜 필요한가
    반응 분석(air.index_reaction_profiles)의 키는 family 이고, 서비스 테이블
    (air.event_sector_impact_profiles)의 키는 type_code 다. family 12종이
    type_code 8종으로 다대일로 접히므로 그냥 바꿔 넣으면 CPI 반응과 PPI 반응이
    한 칸에 섞인다. 그래서 family 를 variant_key 에 담아 행을 나눈다 (A안).

핵심 원칙
    **모르는 family 가 오면 추측하지 않고 멈춘다.** 새 지표가 추가될 때 조용히
    엉뚱한 칸에 들어가는 것을 막는 것이 이 모듈의 존재 이유다.

쓰는 법
    from family_map import load_map, type_code_for, variant_key_for
    m = load_map()
    type_code_for(m, "CPI")                      -> 'MACRO_RELEASE.INFLATION'
    variant_key_for("CPI", "without_other_ecos_in_window")
                                                 -> 'CPI|without_other_ecos_in_window'
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAP_PATH = HERE / "family_type_map.json"

# without_macro_and_disclosure_in_window: 거시 + 섹터 공시 겹침 제외. 최종 결과 묶음 (2026-12-07 확정)
COHORTS = ("all_exact_clock", "with_other_ecos_in_window", "without_other_ecos_in_window",
           "without_macro_and_disclosure_in_window")


class UnknownFamily(Exception):
    """매핑에 없는 family. 추측하지 않고 멈춘다."""


class UnpublishableHorizon(Exception):
    """서비스 테이블이 받지 못하는 horizon."""


def load_map(path: Path | None = None) -> dict:
    return json.loads((path or MAP_PATH).read_text(encoding="utf-8"))


def type_code_for(mapping: dict, family: str) -> str:
    table = mapping["family_to_type_code"]
    key = (family or "").strip()
    if key not in table:
        raise UnknownFamily(
            f"매핑에 없는 family: {family!r}\n"
            f"family_type_map.json 에 추가하고, 어느 type_code 로 보낼지 정하세요.\n"
            f"현재 매핑된 family: {', '.join(sorted(table))}"
        )
    return table[key]


def variant_key_for(family: str, cohort: str) -> str:
    """family 와 cohort 를 합쳐 variant_key 를 만든다.

    variant_key 가 서비스 테이블 유니크 키에 들어 있어, 이 값이 다르면 별개 행이 된다.
    """
    fam, coh = (family or "").strip(), (cohort or "").strip()
    if not fam:
        raise UnknownFamily("family 가 비어 있다")
    if coh not in COHORTS:
        raise UnknownFamily(
            f"모르는 cohort: {cohort!r}. 아는 값: {', '.join(COHORTS)}"
        )
    return f"{fam}|{coh}"


def horizon_for(mapping: dict, horizon_days) -> str:
    """horizon_days -> 서비스 테이블 horizon. 받지 못하는 값이면 멈춘다."""
    table = mapping["horizon"]
    value = table.get(str(int(horizon_days)))
    if value is None:
        raise UnpublishableHorizon(
            f"horizon_days={horizon_days} 는 서비스 테이블이 받지 못한다.\n"
            f"{table.get('_gap', '')}"
        )
    return value


def estimate_status_for(mapping: dict, status: str, usable: bool) -> str:
    """반응 분석 상태 -> 서비스 테이블 상태.

    측정을 쓸 수 없으면(usable=False: 보류·표본 부족·배율 없음) 'ready' 로 보내지 않는다.
    2026-12-08 부터 별점이 아니라 측정 사용 가능 여부로 판단한다 (마이그레이션 23).
    """
    table = mapping["estimate_status"]
    key = (status or "").strip()
    if key not in table or key.startswith("_"):
        raise UnknownFamily(
            f"모르는 estimate_status: {status!r}. "
            f"아는 값: {', '.join(k for k in table if not k.startswith('_'))}"
        )
    mapped = table[key]
    if mapped == "ready" and not usable:
        return "low_sample"
    return mapped


def check(mapping: dict, observed_families, known_type_codes) -> list[str]:
    """매핑의 건전성을 검사한다. 문제 목록을 돌려준다 (비어 있으면 정상).

    ① 관측된 family 가 전부 매핑에 있는가
    ② 매핑의 type_code 가 전부 event_types 에 있는가
    ③ 매핑에만 있고 관측되지 않은 family 는 무엇인가 (경고)
    """
    problems = []
    table = mapping["family_to_type_code"]

    missing = sorted(set(observed_families) - set(table))
    if missing:
        problems.append(f"[오류] 매핑에 없는 family {len(missing)}종: {', '.join(missing)}")

    unknown = sorted(set(table.values()) - set(known_type_codes))
    if unknown:
        problems.append(f"[오류] event_types 에 없는 type_code: {', '.join(unknown)}")

    unused = sorted(set(table) - set(observed_families))
    if unused:
        problems.append(f"[경고] 매핑에 있으나 관측되지 않은 family: {', '.join(unused)}")

    return problems
