"""family -> type_code 매핑을 실제 DB 상태와 대조한다.

검사 세 가지
    ① 관측된 family 가 전부 매핑에 있는가            (없으면 오류)
    ② 매핑의 type_code 가 전부 event_types 에 있는가  (없으면 오류)
    ③ 매핑에만 있고 관측되지 않은 family             (경고)

DB 에서 입력 뽑기 — 아래 두 쿼리를 돌려 CSV 로 저장한다.
`db/queries/verify_family_map.sql` 에 같은 쿼리가 있다.

    select distinct family from air.index_reaction_profiles order by 1;
    select type_code from air.event_types order by 1;

쓰는 법
    python verify_family_map.py --families families.csv --type-codes type_codes.csv
    python verify_family_map.py                 # 커밋된 스냅샷으로 점검 (네트워크 불필요)

스냅샷은 2026-12-06 운영 DB 조회값이다. DB 가 바뀌면 다시 뽑아 넣는다.
"""
import argparse, csv, json, sys
from pathlib import Path

from family_map import check, load_map

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE / "family_map_db_snapshot.json"


def read_column(path: Path) -> list[str]:
    """한 열짜리 CSV 나 줄바꿈 목록을 읽는다. 머리글이 있으면 건너뛴다."""
    rows = [r for r in csv.reader(path.read_text(encoding="utf-8-sig").splitlines()) if r]
    values = [r[0].strip() for r in rows if r[0].strip()]
    if values and values[0].lower() in ("family", "type_code"):
        values = values[1:]
    return values


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", type=Path, help="air.index_reaction_profiles 의 distinct family")
    ap.add_argument("--type-codes", type=Path, help="air.event_types 의 type_code")
    args = ap.parse_args()

    if args.families and args.type_codes:
        observed = read_column(args.families)
        type_codes = read_column(args.type_codes)
        source = "DB 추출 파일"
    elif args.families or args.type_codes:
        print("--families 와 --type-codes 는 함께 줘야 한다", file=sys.stderr)
        return 2
    else:
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        observed, type_codes = snap["observed_families"], snap["type_codes"]
        source = f"커밋된 스냅샷 ({snap['measured_at']})"

    mapping = load_map()
    problems = check(mapping, observed, type_codes)

    print(f"입력: {source}")
    print(f"  관측 family {len(observed)}종 / event_types {len(type_codes)}종 / "
          f"매핑 {len(mapping['family_to_type_code'])}종")
    errors = [p for p in problems if p.startswith("[오류]")]
    for p in problems:
        print("  " + p)
    if not problems:
        print("  문제 없음")
    if errors:
        print(f"\n실패: 오류 {len(errors)}건. 매핑을 고치거나 family 를 추가하세요.")
        return 1
    print("\n통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
