"""반응 분석 입력·결과 폴더 위치 해석.

반응 분석의 입력 스냅샷과 결과(`pilot-v1`, `full-ecos-v2`, `sectors-v3`, `market-adjusted-v4`,
`threshold-check`, `storage`)는 저장소에 두지 않는다 (`.gitignore` 가 `data/` 를 막는다).
받은 공유 폴더의 `analysis-data/parquet/reaction/data` 를 **AIR_REACTION_ROOT** 로 지정한다.

    PowerShell:  $env:AIR_REACTION_ROOT = "<받은 위치>\\analysis-data\\parquet\\reaction\\data"
    bash:        export AIR_REACTION_ROOT="<받은 위치>/analysis-data/parquet/reaction/data"

지정하지 않으면 옛 배치(이 폴더의 data/)로 넘어가지 않고 멈춘다.
옛 배치에는 별점(`importance_*`)이 없는 낡은 사본이 남아 있을 수 있다.

`air_paths` 와 이름을 나눈 이유: `shared/ecos/air_paths.py` 가 sys.path 앞에 끼어들어
같은 이름의 모듈을 가린다.
"""
import os
from pathlib import Path


def reaction_root() -> Path:
    """반응 분석 입력·결과 폴더. AIR_REACTION_ROOT 가 없으면 안내하며 멈춘다."""
    root = os.environ.get("AIR_REACTION_ROOT")
    if not root:
        raise SystemExit(
            "AIR_REACTION_ROOT 가 설정되지 않았습니다.\n"
            "받은 공유 폴더의 analysis-data/parquet/reaction/data 를 지정하세요.\n"
            "예) export AIR_REACTION_ROOT=\"<받은 위치>/analysis-data/parquet/reaction/data\""
        )
    expanded = os.path.expanduser(os.path.expandvars(str(root)))
    if "$" in expanded:
        raise SystemExit(f"AIR_REACTION_ROOT 에 펼쳐지지 않은 환경변수가 있습니다: {root}")
    return Path(expanded).resolve()
