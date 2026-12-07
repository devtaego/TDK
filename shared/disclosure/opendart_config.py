"""OpenDART 인증키 로더.

키 우선순위:
1. 환경변수 AIR_OPENDART_API_KEY
2. air-events/.env 파일의 AIR_OPENDART_API_KEY=... 한 줄

키 값은 어디에도 출력하지 않는다. 로그·에러 메시지에는 마스킹된 형태만 쓴다.
ECOS 키(air-ecos/.env)는 읽지 않는다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ENV_NAME = "AIR_OPENDART_API_KEY"
ENV_FILE = Path(__file__).resolve().parent / ".env"
# OpenDART 인증키는 40자리 영숫자다.
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9]{40}$")


class OpenDartKeyError(RuntimeError):
    pass


def mask(key: str) -> str:
    """로그용 마스킹. 앞 4자리와 길이만 남긴다."""
    if not key:
        return "<empty>"
    return f"{key[:4]}…(len={len(key)})"


def _read_env_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == ENV_NAME:
            return value.strip().strip('"').strip("'")
    return None


def load_opendart_key(env_file: Path = ENV_FILE) -> str:
    """OpenDART 인증키를 반환한다. 없거나 형식이 틀리면 OpenDartKeyError."""
    key = os.environ.get(ENV_NAME, "").strip() or (_read_env_file(env_file) or "")
    if not key:
        raise OpenDartKeyError(
            f"{ENV_NAME}가 없습니다. 환경변수 또는 air-events/.env에 설정하세요."
        )
    if not _KEY_PATTERN.match(key):
        raise OpenDartKeyError(
            f"{ENV_NAME} 형식이 맞지 않습니다({mask(key)}). 40자리 영숫자인지 확인하세요."
        )
    return key


if __name__ == "__main__":
    # 값을 출력하지 않고 설정 여부만 확인한다.
    try:
        k = load_opendart_key()
    except OpenDartKeyError as exc:
        print(f"NG: {exc}")
        raise SystemExit(1)
    print(f"OK: {ENV_NAME} 로드됨 ({mask(k)})")
