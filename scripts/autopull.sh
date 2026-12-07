#!/usr/bin/env bash
# 맥 시연 서버용: 30초마다 원격 브랜치를 확인해서 새 커밋이 있으면 받아 온다.
# 서버를 uvicorn --reload 로 띄워 두면 파이썬 변경은 자동으로 다시 읽고, web/ 화면 파일은 받자마자 바로 반영된다.
# .env 등 커밋되지 않은 파일은 건드리지 않는다 (fast-forward만, 충돌 나면 건너뜀).
# 실행: bash scripts/autopull.sh   (멈춤: Ctrl+C)
set -u
cd "$(dirname "$0")/.."
BR="$(git rev-parse --abbrev-ref HEAD)"
while true; do
  if git fetch -q origin "$BR" 2>/dev/null; then
    L="$(git rev-parse HEAD)"; R="$(git rev-parse "origin/$BR")"
    if [ "$L" != "$R" ] && git merge-base --is-ancestor "$L" "$R"; then
      git merge -q --ff-only "origin/$BR" && echo "$(date '+%H:%M:%S') 업데이트: $(git log --oneline -1)"
    fi
  fi
  sleep 30
done
