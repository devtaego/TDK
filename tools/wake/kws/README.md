# '키바야' 발음 전용 호출어 모델 (KWS: 로그멜 + 작은 CNN)

지금 앱이 쓰는 기본 호출어 모델은 이 방식이에요. `tools/wake/build.sh`는 예전 Create ML 소리 분류기 경로예요(일반 소리용 특징이라 낱말을 잘 못 가름, v3·v4 기준 미달).
`build.sh`(또는 `make_data.py`)는 학습 자료(`data/wake/set`·`test`·`test_kiba`)를 만들 때만 쓰고, 모델은 아래로 만들어요.

## 설치 (맥, 한 번)
```bash
python3.12 -m venv ~/kws-venv
~/kws-venv/bin/pip install torch numpy coremltools
```

## 명령 (저장소 맨 위에서)
```bash
.venv/bin/python tools/wake/make_data.py                                   # 자료 만들기 (녹음 data/wake/rec는 그대로)
~/kws-venv/bin/python tools/wake/kws/train_kws.py --data data/wake --out /tmp/kws.mlmodel --epochs 20   # 학습 (M 시리즈 1에폭 약 1분)
~/kws-venv/bin/python tools/wake/kws/export_kws.py /tmp/kws.pt /tmp/kws.mlmodel data/wake            # eval 모드로 다시 내보내고 PyTorch·Core ML(뉴럴엔진 포함) 점수 비교
~/kws-venv/bin/python tools/wake/kws/eval_cm.py /tmp/kws.mlmodel data/wake                           # 기준값별 채점
```
- 출력 모델: 입력 `audio` float32 [16000](16kHz 1초), 출력 `kibaya` 확률 하나, neuralnetwork `.mlmodel` 한 파일. 앱은 1초 링버퍼를 0.25초마다 돌림(cpuAndGPU).
- 앞단은 아이폰 뉴럴엔진(fp16)에서 넘치지 않게 입력을 1/32로 줄이고 log 바닥값 1e-4를 씀. 바꾸면 export_kws.py의 '최대 차이'가 작게 나오는지 꼭 확인.

## 기준값 고르는 법
`eval_cm.py`가 기준값마다 처음 듣는 목소리 키바야(`test/kibaya`), 다른 말 오인(`test/other`), 키바 자기 목소리 오인(`test_kiba/other`)을 보여 줘요.
- 올리는 기준: 키바야 90% 이상, 다른 말 오인 5% 이하, 키바 목소리 오인 5% 이하.
- `idle`(대기 중): 위 기준을 넘는 범위의 가운데쯤. `talk`(키바가 말하는 중): 키바 목소리 오인이 0이고 키바야가 80% 이상인 값보다 조금 위.
- 통과하면 `data/wake/KibaWake.mlmodel`로 두고 옆에 `data/wake/KibaWake.json`(예: `{"idle":0.45,"talk":0.6}`)을 둠 → `/health`의 `wake_thr`로 웹이 받아 씀. 미달이면 `KibaWake.vN-weak.mlmodel`로 이름만 바꿔 보관.
- 2차(kws2, 12-09) 결과: 0.30~0.65에서 100% / 0% / 0% (20 / 64 / 465개). 시험 키바야가 20개뿐이라 폰 실기 확인이 필요해요.
