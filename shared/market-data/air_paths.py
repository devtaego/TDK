"""DuckDB 파일 위치 해석.

저장소에는 데이터를 두지 않는다. `.gitignore` 가 `*.duckdb` 와 `data/` 를 막는다.
받은 공유 폴더의 `analysis-data/duckdb` 를 **AIR_DUCKDB_ROOT** 로 지정한다.

    PowerShell:  $env:AIR_DUCKDB_ROOT = "<받은 위치>\\analysis-data\\duckdb"
    bash:        export AIR_DUCKDB_ROOT="<받은 위치>/analysis-data/duckdb"

지정하지 않으면 옛 배치(shared/data/duckdb/)를 쓴다.
읽기 전용으로 여는 코드는 파일이 없을 때 조용히 넘어가지 않고
어느 변수가 필요한지 알리며 멈춘다.

파일 이름은 공유 폴더 기준이다: ecos.duckdb, dart_all.duckdb,
dart_web_time.duckdb, kind_timed_v2.duckdb, market.duckdb, news.duckdb, reactions.duckdb
"""
import os
from pathlib import Path

LEGACY_ROOT = Path(__file__).resolve().parent.parent / "data" / "duckdb"


def duckdb_root() -> Path:
    """DuckDB 파일들이 모여 있는 폴더."""
    root = os.environ.get("AIR_DUCKDB_ROOT")
    if root:
        expanded = os.path.expanduser(os.path.expandvars(str(root)))
        if "$" in expanded:
            raise SystemExit(
                f"AIR_DUCKDB_ROOT 에 펼쳐지지 않은 환경변수가 있습니다: {root}"
            )
        return Path(expanded).resolve()
    return LEGACY_ROOT


def duckdb_path(name: str, must_exist: bool = False) -> Path:
    """`name` 파일의 경로. must_exist 면 없을 때 안내하며 멈춘다."""
    path = duckdb_root() / name
    if must_exist and not path.exists():
        raise SystemExit(
            f"DuckDB 파일이 없습니다: {path}\n"
            f"받은 공유 폴더의 analysis-data/duckdb 를 AIR_DUCKDB_ROOT 로 설정하세요.\n"
            f"예) export AIR_DUCKDB_ROOT=\"<받은 위치>/analysis-data/duckdb\""
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    return path
