"""마이그레이션 SQL 파일 하나를 운영 DB 에 적용하고, 만든 표와 읽기 권한을 확인한다.

연결 문자열은 환경변수 AIR_ANOMALY_DATABASE_URL (흐름 5·6 판정 작업과 같은 연결). 값은 출력하지 않는다.
보통 apply_migration.ps1 이 작업 스케줄러와 같은 암호화 설정에서 꺼내 넘긴다.

    python apply_migration.py migrations/31_anomaly_runs_holds.sql --expect air.anomaly_runs air.anomaly_holds
"""
import argparse
import os
import sys
from pathlib import Path

import psycopg

ENV = "AIR_ANOMALY_DATABASE_URL"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sql", type=Path)
    ap.add_argument("--expect", nargs="*", default=[], help="적용 뒤 있어야 하는 표 (air.이름)")
    args = ap.parse_args()
    url = os.environ.get(ENV)
    if not url:
        print(f"{ENV} 가 없다. apply_migration.ps1 로 실행한다", file=sys.stderr)
        return 2
    sql = args.sql.read_text(encoding="utf-8")
    try:
        with psycopg.connect(url, autocommit=True) as conn:  # 파일 안의 begin; … commit; 이 트랜잭션을 맡는다
            conn.execute(sql)
            ok = True
            for t in args.expect:
                exists, readable, writable = conn.execute(
                    "select to_regclass(%s) is not null, "
                    "coalesce(has_table_privilege('service_role', to_regclass(%s), 'select'), false), "
                    "coalesce(has_table_privilege(current_user, to_regclass(%s), 'insert,delete,update'), false)",
                    (t, t, t)).fetchone()
                print(f"{t}: {'있음' if exists else '없음'}, service_role 읽기 {'가능' if readable else '불가'}, "
                      f"이 연결(판정 작업) 쓰기 {'가능' if writable else '불가'}")
                ok &= bool(exists and readable)
            conn.execute("notify pgrst, 'reload schema'")  # 앱(PostgREST)이 새 표를 바로 보게
    except psycopg.Error as e:  # 연결 문자열이 섞일 수 있는 메시지 전체 대신 종류·SQLSTATE 만
        msg = getattr(getattr(e, "diag", None), "message_primary", None)  # 서버가 보낸 오류 문장 (연결 문자열 없음)
        print(f"적용 실패: {type(e).__name__} (SQLSTATE {getattr(e, 'sqlstate', None)}) {msg or ''}", file=sys.stderr)
        return 1
    print(f"{args.sql.name} 적용 {'완료' if ok else '했지만 확인 실패'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
