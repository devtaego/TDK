#!/bin/sh
# '키바야' 전용 모델 한 번에 만들기 (맥, 저장소 맨 위에서): 자료 만들기 → 학습 → data/wake/KibaWake.candidate.mlmodel
# 후보는 서버가 내주지 않는다. 시험 숫자가 기준(docs/WAKE.md)을 넘으면 KibaWake.mlmodel로 이름을 바꿔 올리고, 앱을 다시 켜면 새 모델을 받는다. 일레븐랩스를 빼려면: sh tools/wake/build.sh --no-eleven
set -e
cd "$(dirname "$0")/../.."
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
# 녹음·모델 백업: 저장소 밖(~/Documents/KIBA-wake)에 복사만 함 (지우지 않음). 저장소를 다시 받거나 정리해도 녹음이 남게
BK="$HOME/Documents/KIBA-wake"; mkdir -p "$BK"
[ -d data/wake/rec ] && cp -Rn data/wake/rec "$BK/" 2>/dev/null || true
# 백업에만 있는 녹음(저장소를 새로 받은 경우)은 다시 가져옴
[ -d "$BK/rec" ] && mkdir -p data/wake && cp -Rn "$BK/rec" data/wake/ 2>/dev/null || true
"$PY" tools/wake/make_data.py "$@"
swift tools/wake/train.swift data/wake/set data/wake/KibaWake.candidate.mlmodel
cp data/wake/KibaWake.candidate.mlmodel "$BK/KibaWake-$(date +%Y%m%d-%H%M).mlmodel"  # 모델도 날짜별로 보관 (나빠지면 되돌리기)
