#!/bin/sh
# '키바야' 전용 모델 한 번에 만들기 (맥, 저장소 맨 위에서): 자료 만들기 → 학습 → data/wake/KibaWake.mlmodel
# 앱을 다시 켜면 새 모델을 받는다. 일레븐랩스를 빼려면: sh tools/wake/build.sh --no-eleven
set -e
cd "$(dirname "$0")/../.."
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
"$PY" tools/wake/make_data.py "$@"
swift tools/wake/train.swift data/wake/set data/wake/KibaWake.mlmodel
