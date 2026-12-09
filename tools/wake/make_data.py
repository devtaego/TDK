"""'키바야' 호출어 학습 자료 만들기 (맥에서 실행).

    python tools/wake/make_data.py            # 맥 음성 + 일레븐랩스 목소리 + 녹음한 소리
    python tools/wake/make_data.py --no-eleven

만드는 것: data/wake/set/{kibaya,other,background}/*.wav (16kHz 모노)
- kibaya: "키바야" 한 번이 1초 안에 들어간 소리
- other: 비슷한 말(키보드·기분이야·키바예요…), 키바가 자주 하는 말, 평범한 문장
- background: 조용한 방, 잡음
재료:
- 맥 'say' 한국어 목소리 (말 빠르기 여러 가지)
- 일레븐랩스 목소리 여러 개 (.env의 ELEVENLABS_API_KEY, 만든 소리는 data/wake/cache에 남겨 다시 돌려도 돈이 안 듦)
- 설정 › 호출어 녹음으로 모은 내 목소리 (data/wake/rec)
각 소리는 크기·위치·잡음을 바꿔 여러 벌로 늘린다. numpy 없이 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import random
import shutil
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WAKE = ROOT / "data" / "wake"
SR = 16000

POS = ["키바야", "키바야.", "키바야!", "키바야?", "키바야~", "키바 야", "키이바야"]
# 비슷한 실제 말만 '아니다'로. '피바야·티바야·기바·카바야'처럼 한 소리만 다른 가짜 말은 뺌:
# 사람이 쓸 일이 없고, 다른 사람이 말한 '키바야'가 바로 그렇게 들리기 때문에 넣으면 처음 듣는 목소리의 '키바야'를 놓침 (v3·v4의 원인)
NEG = ["키보드", "기분이야", "기다려", "키위야", "피바다", "이봐요", "키바가 뭐야", "키바예요", "키바의 브리핑이에요", "키바는",
       "비바", "기억나", "잘 봐야 해", "가방아", "키다리", "키워야", "가봐야", "치워야",
       "키움증권", "이바지", "키바가", "키바도", "키바랑", "키박스", "기봐", "이거 봐야 돼", "키가 커", "바빠", "기다리세요", "바야흐로"]
SENT = ["삼성전자 얼마야", "오늘 코스피 어때", "SK하이닉스 왜 올랐어", "내 수익률 알려 줘", "브리핑 해 줘", "그만", "다음",
        "오늘 날씨 어때", "점심 뭐 먹을까", "회의는 세 시에 시작해요", "엔비디아는 어제 2퍼센트 올랐어요",
        "지금 보유 중인 종목은 다섯 개예요", "네, 말씀하세요", "필요하면 언제든 불러 주세요", "오늘 미국 증시는 혼조로 마감했어요",
        "삼성전자는 7만 2천 원이에요", "환율은 천삼백팔십 원이에요", "공시가 하나 있어요", "잠깐만 기다려 주세요",
        "그거 다시 말해 줘", "테슬라 뉴스 있어", "알림 꺼 줘", "고마워", "안녕하세요 반갑습니다"]


# ---------- 소리 다루기 (16bit 모노)
def read_wav(p: Path) -> list[float]:
    with wave.open(str(p)) as w:
        n, ch, sw, sr = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError(f"16bit만: {p}")
    a = array.array("h", raw)
    if sys.byteorder == "big":
        a.byteswap()
    x = [a[i] / 32768 for i in range(0, len(a), ch)]
    return resample(x, sr) if sr != SR else x


def write_wav(p: Path, x: list[float]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    a = array.array("h", (max(-32767, min(32767, int(v * 32767))) for v in x))
    if sys.byteorder == "big":
        a.byteswap()
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(a.tobytes())


def resample(x: list[float], sr: int) -> list[float]:
    n = int(len(x) * SR / sr)
    r = sr / SR
    out = []
    for i in range(n):
        t = i * r; j = int(t); f = t - j
        out.append(x[j] * (1 - f) + (x[j + 1] if j + 1 < len(x) else 0) * f)
    return out


def speed(x: list[float], f: float) -> list[float]:
    """빠르기·높낮이를 함께 바꿈 (f>1이면 빠르고 높게). 같은 목소리도 다른 사람처럼 들리게 해 처음 듣는 목소리에 강해짐."""
    n = max(1, int(len(x) / f))
    out = []
    for i in range(n):
        t = i * f; j = int(t); g = t - j
        out.append(x[j] * (1 - g) + (x[j + 1] if j + 1 < len(x) else 0) * g if j < len(x) else 0.0)
    return out


def chunks(x: list[float], n: int, cap: int) -> list[list[float]]:
    """긴 소리를 1초 조각으로 (모델이 1초 창으로 보므로). 너무 많지 않게 cap개까지 고르게."""
    if len(x) <= n:
        return [x]
    starts = list(range(0, len(x) - n + 1, n // 2))
    if len(starts) > cap:
        starts = random.sample(starts, cap)
    return [x[s:s + n] for s in starts]


def rms(x: list[float]) -> float:
    return math.sqrt(sum(v * v for v in x) / max(1, len(x)))


def trim(x: list[float], frame: int = 320) -> list[float]:
    """앞뒤 조용한 부분 자르기 (가장 큰 구간의 6% 아래는 조용함으로 봄)."""
    fr = [rms(x[i:i + frame]) for i in range(0, len(x), frame)]
    if not fr:
        return x
    th = max(fr) * 0.06
    on = [i for i, v in enumerate(fr) if v > th]
    if not on:
        return []
    a, b = max(0, on[0] - 2), min(len(fr), on[-1] + 3)
    return x[a * frame:b * frame]


def noise(n: int, level: float, pink: bool) -> list[float]:
    out, b = [], [0.0] * 3
    for _ in range(n):
        w = random.uniform(-1, 1)
        if pink:  # 간단한 핑크 잡음
            b[0] = 0.99765 * b[0] + w * 0.0990460; b[1] = 0.96300 * b[1] + w * 0.2965164; b[2] = 0.57000 * b[2] + w * 1.0526913
            w = (b[0] + b[1] + b[2] + w * 0.1848) * 0.25
        out.append(w * level)
    return out


def norm(x: list[float], peak: float) -> list[float]:
    m = max((abs(v) for v in x), default=0)
    return [v * peak / m for v in x] if m > 0 else x


def babble(beds: list[list[float]], n: int) -> list[float]:
    """발표장 웅성거림: 말소리 3~5개를 겹쳐 작게."""
    out = [0.0] * n
    for b in random.sample(beds, min(len(beds), random.randint(3, 5))):
        s0 = random.randint(0, max(0, len(b) - n))
        for i, v in enumerate(b[s0:s0 + n]):
            out[i] += v
    return norm(out, random.uniform(0.02, 0.12))


def claps(n: int) -> list[float]:
    """박수: 짧은 잡음 덩어리를 여기저기."""
    out = [0.0] * n
    for _ in range(random.randint(4, 14)):
        at, amp = random.randint(0, n - 1), random.uniform(0.05, 0.3)
        for i in range(at, min(n, at + 600)):
            out[i] += random.uniform(-1, 1) * amp * math.exp(-(i - at) / 120)
    return out


ESC_DIR = WAKE / "esc50" / "ESC-50-master" / "audio"  # 공개 생활 소음 ESC-50 (CC BY-NC, 사람 말 없음). 커밋 안 함


def esc_clips(folds: set[int]) -> list[tuple[str, list[float]]]:
    """ESC-50 실제 생활 소음을 16kHz로 (캐시 cache/esc16). 파일 이름 {fold}-{id}-{take}-{class}.wav. 1~4겹은 학습, 5겹은 고정 시험."""
    if not ESC_DIR.exists():
        return []
    try:
        import numpy as np
    except ImportError:  # 서버 .venv엔 numpy가 없음 (12/9 2바퀴 실패): 느리지만 순수 파이썬으로 (16kHz 캐시는 한 번만 만듦)
        np = None
    c16 = WAKE / "cache" / "esc16"; c16.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(ESC_DIR.glob("*.wav")):
        try:
            fold = int(f.name.split("-")[0])
        except ValueError:
            continue
        if fold not in folds:
            continue
        g = c16 / f.name
        if not g.exists() and np is None:
            write_wav(g, read_wav(f))
        if not g.exists():
            with wave.open(str(f)) as w:
                sr, ch, raw = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
            a = np.frombuffer(raw, dtype="<i2").astype(np.float32)[::ch] / 32768
            if sr != SR:
                a = np.interp(np.arange(0, len(a), sr / SR), np.arange(len(a)), a).astype(np.float32)
            write_wav(g, a.tolist())
        out.append((f.name.rsplit("-", 1)[-1][:-4], read_wav(g)))
    return out


def loud_windows(x: list[float], k: int) -> list[list[float]]:
    """5초 소리에서 소리가 큰 1초 창 k개 (조용한 구간은 쓸모 없음)."""
    ws = [x[i:i + SR] for i in range(0, max(1, len(x) - SR + 1), SR // 2)]
    ws = [w for w in ws if len(w) == SR]
    ws.sort(key=lambda w: -sum(v * v for v in w))
    return [w for w in ws[:k] if max(abs(v) for v in w) > 0.01]


def thing_noise(n: int, kind: int) -> list[float]:
    """사람 목소리 없는 생활 잡음 (12/9 잡음 오인 줄이기): 0 키보드, 1 문 닫힘, 2 음악, 3 접시·컵, 4 TV 효과음(휘익·뿅)."""
    out = [0.0] * n
    if kind == 0:  # 키보드: 짧고 높은 딸깍 여러 번
        t = random.randint(0, 800)
        while t < n:
            amp = random.uniform(0.03, 0.2)
            for i in range(t, min(n, t + 160)):
                out[i] += random.uniform(-1, 1) * amp * math.exp(-(i - t) / 25)
            t += random.randint(900, 4000)
    elif kind == 1:  # 문 닫힘: 낮은 쿵 + 덜컹
        at, f, amp = random.randint(0, n // 2), random.uniform(50, 120), random.uniform(0.2, 0.6)
        for i in range(at, n):
            d = (i - at) / SR
            out[i] += amp * math.exp(-d * 9) * (math.sin(2 * math.pi * f * d) + 0.5 * random.uniform(-1, 1) * math.exp(-d * 40))
    elif kind == 2:  # 음악: 화음 2~3개를 바꿔 가며, 배음 포함
        seg = SR // random.choice([2, 4])
        for s0 in range(0, n, seg):
            root = random.choice([110, 131, 147, 165, 196, 220, 262]) * random.choice([1, 2])
            fs = [root, root * random.choice([1.25, 1.19]), root * 1.5]
            for i in range(s0, min(n, s0 + seg)):
                d = (i - s0) / SR
                env = min(1, d * 30) * math.exp(-d * 2)
                out[i] += sum(0.08 * math.sin(2 * math.pi * f * h * i / SR) / h for f in fs for h in (1, 2, 3)) * env
    elif kind == 3:  # 접시·컵: 높은 금속성 울림
        for _ in range(random.randint(1, 4)):
            at, amp = random.randint(0, n - 1), random.uniform(0.05, 0.3)
            fs = [random.uniform(1500, 5000) for _ in range(3)]
            for i in range(at, min(n, at + 6000)):
                d = (i - at) / SR
                out[i] += amp * math.exp(-d * 25) * sum(math.sin(2 * math.pi * f * d) for f in fs) / 3
    else:  # TV 효과음: 위아래로 미끄러지는 음
        f0, f1, amp = random.uniform(200, 1500), random.uniform(200, 3000), random.uniform(0.05, 0.25)
        ph = 0.0
        for i in range(n):
            f = f0 + (f1 - f0) * i / n
            ph += 2 * math.pi * f / SR
            out[i] = amp * math.sin(ph) * (0.5 + 0.5 * math.sin(2 * math.pi * 4 * i / SR))
    return out


def room(x: list[float]) -> list[float]:
    """간단한 울림(강당): 늦게 오는 메아리 몇 개."""
    out = x[:] + [0.0] * 4000
    for d, g in ((random.randint(400, 900), 0.35), (random.randint(1200, 2000), 0.22), (random.randint(2500, 3800), 0.12)):
        for i, v in enumerate(x):
            out[i + d] += v * g
    return out[:len(x) + 2000]


def place(word: list[float], length: int, bed: list[float] | None = None) -> list[float]:
    """1초 바탕 안 무작위 위치에 소리를 놓음 (소리가 더 길면 그대로)."""
    if len(word) >= length:
        out = word[:]
    else:
        off = random.randint(0, length - len(word))
        out = [0.0] * off + word + [0.0] * (length - off - len(word))
    if bed:
        s = random.randint(0, max(0, len(bed) - len(out)))
        seg = bed[s:s + len(out)]
        out = [v + (seg[i] if i < len(seg) else 0) for i, v in enumerate(out)]
    return out


# ---------- 재료 만들기
def mac_voices() -> list[str]:
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    except Exception:
        return []
    import re
    vs = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s+ko[_-]KR\b", line)
        if m and m.group(1).strip() not in vs:
            vs.append(m.group(1).strip())
    return vs


def say(text: str, voice: str, rate: int, cache: Path) -> Path | None:
    p = cache / "mac" / (hashlib.md5(f"{voice}|{rate}|{text}".encode()).hexdigest() + ".wav")
    if p.exists():
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(p), "--data-format=LEI16@16000", text],
                       check=True, capture_output=True, timeout=30)
        return p
    except Exception:
        return None


def eleven_key() -> str:
    env = ROOT / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        if line.strip().startswith("ELEVENLABS_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


CACHE_ONLY = False  # --eleven-cache-only: 이미 받아 둔 일레븐랩스 소리만 씀


def eleven_voices(key: str, n: int) -> list[str]:
    import httpx
    r = httpx.get("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": key}, timeout=20)
    r.raise_for_status()
    kv = kiba_voice()  # 키바 자신의 목소리는 '키바야' 정답에서 뺌
    return [v["voice_id"] for v in r.json().get("voices", []) if v["voice_id"] != kv][:n]


def eleven(text: str, voice: str, stab: float, key: str, cache: Path) -> Path | None:
    p = cache / "eleven" / (hashlib.md5(f"{voice}|{stab}|{text}".encode()).hexdigest() + ".wav")
    if p.exists():
        return p
    if CACHE_ONLY:  # 캐시에 없으면 부르지 않음 (일레븐랩스 사용량 0, 12/9)
        return None
    import httpx
    try:
        r = httpx.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}", params={"output_format": "pcm_16000"},
                       headers={"xi-api-key": key},
                       json={"text": text, "model_id": "eleven_multilingual_v2",
                             "voice_settings": {"stability": stab, "similarity_boost": 0.75}}, timeout=30)
        if r.status_code != 200:
            print("  일레븐랩스", r.status_code, r.text[:120])
            return None
    except Exception as e:
        print("  일레븐랩스 실패", e)
        return None
    pcm = array.array("h", r.content[: len(r.content) // 2 * 2])
    if sys.byteorder == "big":
        pcm.byteswap()
    write_wav(p, [v / 32768 for v in pcm])
    return p


# ---------- 일레븐랩스 목소리 디자인: 설명으로 새 목소리를 즉석에서 만들어 '키바야'를 읽힘 (12/9, 사람 녹음 없이 목소리 수를 늘림)
# 한 번 부르면 서로 다른 새 목소리 3개가 같은 글을 읽은 소리가 옴. 저장하지 않는 목소리라 계정 목소리 수와 무관.
AGES = ["20대", "30대", "40대", "50대", "60대", "70대"]
SEXES = ["남성", "여성"]
TRAITS = ["낮고 굵은", "높고 맑은", "허스키한", "부드럽고 조용한", "또박또박 크게 말하는", "빠르게 말하는", "천천히 말하는",
          "경상도 억양이 있는", "전라도 억양이 있는", "충청도 억양이 있는", "살짝 쉰", "밝고 활기찬", "무뚝뚝한", "콧소리가 섞인"]
POS_SCRIPT = "키바야. ... 키바야? ... 키바야! ... 키바야. ... 키바야~ ... 키바야. ... 키바야? ... 키바야! ... 키바야. ... 키바야. ... 키바야? ... 키바야!"


def neg_script() -> str:
    ws = random.sample(NEG, 14) + random.sample(SENT, 4)
    random.shuffle(ws)
    return ". ... ".join(ws) + "."


def design(desc: str, text: str, seed: int, key: str, cache: Path) -> list[list[float]]:
    """설명으로 만든 새 목소리 3개가 text를 읽은 소리 (16kHz). 결과는 cache/design에 남겨 다시 돌려도 돈이 안 듦."""
    d = cache / "design" / hashlib.md5(f"{desc}|{seed}|{text}".encode()).hexdigest()
    if not d.exists() and CACHE_ONLY:
        return []
    if not d.exists():
        import base64
        import httpx
        try:
            r = httpx.post("https://api.elevenlabs.io/v1/text-to-voice/design", params={"output_format": "pcm_16000"},
                           headers={"xi-api-key": key},
                           json={"voice_description": desc, "text": text, "seed": seed, "model_id": "eleven_multilingual_ttv_v2"}, timeout=120)
            if r.status_code != 200:
                print("  목소리 디자인", r.status_code, r.text[:160])
                return []
            d.mkdir(parents=True, exist_ok=True)
            for i, pv in enumerate(r.json().get("previews", [])):
                raw = base64.b64decode(pv.get("audio_base_64", ""))
                if raw[:4] == b"RIFF":
                    (d / f"{i}.wav").write_bytes(raw)
                elif raw[:3] == b"ID3" or raw[:2] in (b"\xff\xfb", b"\xff\xf3"):
                    (d / f"{i}.mp3").write_bytes(raw)
                    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(d / f"{i}.mp3"), str(d / f"{i}.wav")], capture_output=True, timeout=60)
                else:  # pcm_16000
                    pcm = array.array("h", raw[: len(raw) // 2 * 2])
                    if sys.byteorder == "big":
                        pcm.byteswap()
                    write_wav(d / f"{i}.wav", [v / 32768 for v in pcm])
        except Exception as e:
            print("  목소리 디자인 실패", e)
            return []
    out = []
    for f in sorted(d.glob("*.wav")):
        try:
            out.append(read_wav(f))
        except Exception:
            pass
    return out


def split_words(x: list[float], frame: int = 320) -> list[list[float]]:
    """긴 소리를 쉬는 곳(0.15초 이상 조용함)에서 잘라 낱말 하나씩 (0.25~1.3초만)."""
    fr = [rms(x[i:i + frame]) for i in range(0, len(x), frame)]
    if not fr:
        return []
    th = max(fr) * 0.08
    segs, start, quiet = [], None, 0
    for i, v in enumerate(fr + [0.0] * 10):
        if v > th:
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet >= 8:
                a, b = max(0, start - 2), min(len(fr), i - quiet + 3)
                if 0.25 <= (b - a) * frame / SR <= 1.3:
                    segs.append(x[a * frame:b * frame])
                start, quiet = None, 0
    return segs


# 키바가 실제로 하는 말 (키바 목소리로 만들어 '아니다'로 많이 넣음: 자기 목소리에 깨지 않게)
KIBA_SAYS = ["네, 말씀하세요", "키바예요", "키바가 알려 드릴게요", "필요하면 언제든 불러 주세요", "오늘 브리핑을 시작할게요",
             "삼성전자는 지금 7만 2천 원이에요", "어제보다 1.2퍼센트 올랐어요", "다음 소식이에요", "공시가 하나 있어요",
             "보유하신 종목 중에 SK하이닉스가 가장 많이 올랐어요", "미국 증시는 나스닥이 0.8퍼센트 내렸어요",
             "주문 화면을 열었어요", "확인 버튼을 눌러 주세요", "생각하는 중이에요", "잘 못 들었어요, 다시 말씀해 주세요",
             "오늘 내 계좌는 12만 원 늘었어요", "환율은 1380원이에요", "여기까지예요", "키바의 오늘 브리핑이었어요"]


def kiba_voice() -> str:
    env = ROOT / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        if line.strip().startswith("ELEVEN_VOICE_ID="):
            v = line.split("=", 1)[1].strip().strip('"').strip("'")
            if v:
                return v
    return "aiUUgjHa4mpHf6UenZuf"  # app/config.py 기본 목소리


def pick_new_holdout(own: list[Path], n: int, after: str, fixed: Path | None = None) -> set[Path]:
    """after(현지 시각 'YYYY-MM-DD HH:MM') 뒤에 저장된 녹음 중 n개. 이미 고른 파일(fixed 폴더에 있는 이름)이 있으면 그대로 계속 씀
    (녹음이 늘어도 시험 파일이 학습에 새지 않고, 바퀴마다 같은 시험으로 비교). 처음엔 시각순으로 고르게 뽑음."""
    import datetime as _dt
    fixed = fixed or WAKE / "auto" / "fixed" / "test_owner_new" / "kibaya"
    prev = {p.name for p in fixed.glob("*.wav")} if fixed.exists() else set()
    if prev:
        return {p for p in own if p.name in prev}
    cut = _dt.datetime.strptime(after, "%Y-%m-%d %H:%M").timestamp()
    new = sorted((p for p in own if p.stat().st_mtime > cut), key=lambda p: (p.stat().st_mtime, p.name))
    if not new or n <= 0:
        return set()
    return set(new[::max(1, len(new) // n)][:n])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-eleven", action="store_true")
    ap.add_argument("--eleven-voices", type=int, default=30)
    ap.add_argument("--holdout", type=int, default=4, help="학습에 안 쓰고 시험에만 쓸 일레븐랩스 목소리 수 (처음 듣는 목소리 시험)")
    ap.add_argument("--aug", type=int, default=4, help="소리 하나당 늘릴 벌 수")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--eleven-cache-only", action="store_true", help="일레븐랩스는 캐시에 있는 소리만 쓰고 새로 부르지 않음 (사용량 0)")
    ap.add_argument("--design", type=int, default=0, help="일레븐랩스 목소리 디자인으로 새로 만들 목소리 묶음 수 (한 묶음 = 새 목소리 3개, 키바야용·다른 말용 따로). 15%%는 시험용")
    ap.add_argument("--rec-reps", type=int, default=0, help="내 녹음 '키바야' 하나당 늘릴 벌 수 (0이면 aug×3)")
    ap.add_argument("--pos-esc-snr", default="", help="'키바야'(와 같은 비율의 다른 말)에 ESC-50 실제 소음(1~4겹)을 이 SNR 범위(dB)로 섞기, 예: 0,10")
    ap.add_argument("--rec-holdout", type=int, default=0, help="내 녹음 '키바야' 중 이만큼은 학습에서 빼고 data/wake/auto/fixed/test_owner/kibaya로 (고정 시험)")
    ap.add_argument("--rec-holdout-new", type=int, default=0,
                    help="--rec-new-after 이후 생긴 내 녹음 '키바야' 중 이만큼을 학습에서 빼고 data/wake/auto/fixed/test_owner_new/kibaya로 "
                         "(지금 앱 모델이 학습에 못 본 녹음이라 owner-gate 비교가 공정해짐. 한 번 고르면 계속 같은 파일)")
    ap.add_argument("--rec-new-after", default="2026-12-09 19:49", help="지금 앱 모델(r2) 교체 시각. 이 뒤에 저장된 녹음만 새 시험 후보")
    ap.add_argument("--ratio", type=float, default=1.3, help="other 개수 상한 = kibaya 개수 × ratio (한쪽으로 쏠리면 '키바야'를 덜 잡음)")
    a = ap.parse_args()
    global CACHE_ONLY
    CACHE_ONLY = a.eleven_cache_only
    random.seed(a.seed)
    cache, out, test = WAKE / "cache", WAKE / "set", WAKE / "test"
    src: dict[str, list[tuple[str, list[float]]]] = {"kibaya": [], "other": []}
    held: dict[str, list[list[float]]] = {"kibaya": [], "other": []}

    vs = mac_voices()
    print("맥 한국어 목소리:", ", ".join(vs) or "없음")
    for v in vs:
        for r in (140, 170, 200, 230, 260):
            for t in POS:
                if (p := say(t, v, r, cache)): src["kibaya"].append(("mac", read_wav(p)))
            for t in NEG + SENT:
                if (p := say(t, v, r, cache)): src["other"].append(("mac", read_wav(p)))

    key = "" if a.no_eleven else eleven_key()
    if key:  # 키바 목소리 (앱에서 실제로 나오는 목소리)
        kv = kiba_voice()
        for t in KIBA_SAYS + NEG[:12]:
            for stab in (0.4, 0.7):
                if (p := eleven(t, kv, stab, key, cache)): src["other"].append(("kiba", read_wav(p)))
        print("키바 목소리 문장:", sum(1 for s, _ in src["other"] if s == "kiba"))
    # 키바가 실제로 말했던 소리 (서버 음성 캐시 data/tts_cache, 맥 afconvert로 16kHz 변환). 20%는 시험용으로 빼서 '스스로 깨는 비율'을 잰다
    kiba_test: list[list[float]] = []
    tts = sorted(p for p in (ROOT / "data" / "tts_cache").glob("*") if p.suffix.lower() in (".mp3", ".m4a", ".wav"))
    for i, p in enumerate(tts):
        side = p.with_suffix(".txt")  # 서버가 남긴 표시: 키바가 "키바야"라고 직접 읽은 소리는 '아니다'에서 뺌 (앱은 그 경우를 따로 무시함)
        if side.exists() and side.read_text(encoding="utf-8").strip() == "wake":
            continue
        w = cache / "ttsc" / (p.stem + ".wav")
        if not w.exists():
            w.parent.mkdir(parents=True, exist_ok=True)
            try:
                subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(p), str(w)], check=True, capture_output=True, timeout=30)
            except Exception:
                continue
        try:
            x = read_wav(w)
        except Exception:
            continue
        if i % 5 == 0:
            kiba_test.append(x)
        else:
            src["other"].append(("kiba", x))
    print("키바 실제 음성:", len(tts), "개 (시험용", len(kiba_test), "개)")
    for v in vs:  # 맥 목소리로도 키바 문장 (기기 음성으로 읽을 때)
        for t in KIBA_SAYS:
            if (p := say(t, v, 190, cache)): src["other"].append(("kiba", read_wav(p)))
    if key:
        try:
            ev = eleven_voices(key, a.eleven_voices)
        except Exception as e:
            print("일레븐랩스 목소리 목록 실패:", e); ev = []
        random.shuffle(ev)
        hv, ev = ev[:a.holdout], ev[a.holdout:]
        print("일레븐랩스 목소리", len(ev), "개 학습 ·", len(hv), "개 시험용")
        for v in hv:  # 학습에 안 넣는 목소리: 처음 듣는 사람 목소리에서 몇 번 알아듣는지 시험
            for t in POS[:5]:
                if (p := eleven(t, v, 0.5, key, cache)): held["kibaya"].append(read_wav(p))
            for t in random.sample(NEG, 12) + random.sample(SENT, 4):
                if (p := eleven(t, v, 0.5, key, cache)): held["other"].append(read_wav(p))
        for v in ev:
            for stab in (0.3, 0.7):
                for t in POS[:5]:
                    if (p := eleven(t, v, stab, key, cache)): src["kibaya"].append(("eleven", read_wav(p)))
            for t in random.sample(NEG, 12) + random.sample(SENT, 4):
                if (p := eleven(t, v, 0.5, key, cache)): src["other"].append(("eleven", read_wav(p)))

    if key and a.design:
        rng = random.Random(a.seed + 99)
        npos = nneg = 0
        for i in range(a.design):
            desc = f"{rng.choice(AGES)} 한국인 {rng.choice(SEXES)}, {rng.choice(TRAITS)} 목소리. 휴대폰을 앞에 두고 이름을 부르듯 자연스럽게 말하는 한국어."
            hold = i % 7 == 0  # 시험용: 학습에 안 쓰는 새 목소리 (처음 듣는 목소리 시험을 늘림)
            for x in design(desc, POS_SCRIPT, 1000 + i, key, cache):
                for w in split_words(x):
                    (held["kibaya"].append(w) if hold else src["kibaya"].append(("design", w))); npos += 1
            desc2 = f"{rng.choice(AGES)} 한국인 {rng.choice(SEXES)}, {rng.choice(TRAITS)} 목소리. 평소처럼 자연스럽게 말하는 한국어."
            rs = random.getstate(); random.seed(2000 + i); txt = neg_script(); random.setstate(rs)
            for x in design(desc2, txt, 2000 + i, key, cache):
                for w in split_words(x):
                    (held["other"].append(w) if hold else src["other"].append(("design", w))); nneg += 1
        print("목소리 디자인:", a.design, "묶음 → 키바야 조각", npos, "· 다른 말 조각", nneg)

    own = sorted((WAKE / "rec" / "kibaya").glob("*.wav"))
    td0 = WAKE / "auto" / "fixed" / "test_owner" / "kibaya"
    prev = {p.name for p in td0.glob("*.wav")} if td0.exists() else set()
    # 한 번 시험용으로 뺀 파일은 계속 빼 둠 (녹음이 늘어도 시험 파일이 학습에 새지 않게). 처음엔 이름순 고르게
    hold_own = ({p for p in own if p.name in prev} if prev else set(own[::max(1, len(own) // a.rec_holdout)][:a.rec_holdout])) if a.rec_holdout and own else set()
    # 새 시험셋 (12/9 23시): 예전 test_owner 10개는 r2가 학습에 써서 r2 점수가 부풀려짐 → r2 교체 뒤 녹음에서 따로 뺌
    hold_new = pick_new_holdout(own, a.rec_holdout_new, a.rec_new_after) - hold_own if a.rec_holdout_new and own else set()
    if hold_new:
        tdn = WAKE / "auto" / "fixed" / "test_owner_new" / "kibaya"
        tdn.mkdir(parents=True, exist_ok=True)
        for p in hold_new:
            if not (tdn / p.name).exists():
                try:
                    w = trim(read_wav(p))
                except Exception:
                    continue
                if w:
                    write_wav(tdn / p.name, place(norm(w, 0.5), SR) if len(w) < SR else norm(w[:SR], 0.5))
        print("새 내 녹음 시험용(학습 제외, 지금 모델도 못 본 것):", len(hold_new), "→", tdn)
        hold_own = hold_own | hold_new
    if hold_own - hold_new:
        td = WAKE / "auto" / "fixed" / "test_owner" / "kibaya"
        td.mkdir(parents=True, exist_ok=True)
        for p in hold_own - hold_new:
            if not (td / p.name).exists():
                try:
                    w = trim(read_wav(p))
                except Exception:
                    continue
                if w:
                    write_wav(td / p.name, place(norm(w, 0.5), SR) if len(w) < SR else norm(w[:SR], 0.5))
        print("내 녹음 시험용(학습 제외):", len(hold_own - hold_new), "→", td)
    for lb in ("kibaya", "other", "background"):
        for p in sorted((WAKE / "rec" / lb).glob("*.wav")):
            if p in hold_own:
                continue
            try:
                x = read_wav(p)
            except Exception:
                continue
            if lb == "background":
                src.setdefault("bg_rec", []).append(("rec", x))
            else:
                src[lb].append(("rec", x))
    nrec = {k: sum(1 for s, _ in v if s == "rec") for k, v in src.items()}
    print("내 녹음:", nrec)
    if not src["kibaya"]:
        sys.exit("'키바야' 재료가 없어요. 맥 한국어 음성(유나)을 내려받거나 일레븐랩스 키·녹음을 확인해 주세요.")

    for d in (out, test, WAKE / "test_kiba"):
        if d.exists():
            shutil.rmtree(d)
    for lb, xs in held.items():
        for i, x in enumerate(xs):
            w = trim(x)
            if w:
                write_wav(test / lb / f"{i:04d}.wav", place(norm(w, 0.5), SR) if len(w) < SR else norm(w, 0.5))
    for i, x in enumerate(kiba_test):  # 키바 목소리 시험: 1초씩 잘라 모두 'other'여야 함
        for j in range(0, max(1, len(x) - SR), SR // 2):
            write_wav(WAKE / "test_kiba" / "other" / f"{i:03d}_{j // (SR // 2):03d}.wav", x[j:j + SR])
    if held["kibaya"]:
        print("시험용(처음 듣는 목소리):", {k: len(v) for k, v in held.items()}, "→", test)
    beds = [x for _, x in src["other"] if len(x) > SR]  # 뒤에 깔 말소리 (키바가 말하는 중 부르는 경우)
    n = {"kibaya": 0, "other": 0, "background": 0}

    def save(lb: str, x: list[float]) -> None:
        write_wav(out / lb / f"{n[lb]:05d}.wav", x); n[lb] += 1

    snr = [float(v) for v in a.pos_esc_snr.split(",")] if a.pos_esc_snr else []
    esc_w = [w for _, x in esc_clips({1, 2, 3, 4}) for w in loud_windows(x, 2)] if snr else []
    print("양성 소음 섞기:", f"ESC 창 {len(esc_w)}개, SNR {snr}" if esc_w else "안 함")

    def esc_mix(y: list[float]) -> list[float]:
        """시끄러운 곳에서 부르기: 실제 소음 1초를 SNR(dB)에 맞춰 얹음 (말 부분 크기 기준)."""
        nz = random.choice(esc_w)
        sp = max(rms(trim(y) or y), 1e-4)
        g = sp / max(rms(nz), 1e-5) / (10 ** (random.uniform(min(snr), max(snr)) / 20))
        z = [v + g * e for v, e in zip(y, nz)]
        pk = max(1e-6, max(abs(v) for v in z))
        return [v * 0.95 / pk for v in z] if pk > 0.95 else z

    for s, x in src["kibaya"]:
        w = trim(x)
        if not w:
            continue
        reps = (a.rec_reps or a.aug * 3) if s == "rec" else a.aug * 2  # 내 목소리는 더 많이
        for k in range(reps):
            y = norm(w, random.uniform(0.15, 0.9))
            if k:  # 첫 벌은 그대로, 나머지는 빠르기·높낮이를 바꿔 다른 목소리처럼
                y = speed(y, random.choice([0.8, 0.86, 0.92, 1.08, 1.15, 1.22]))
                if len(y) > SR:
                    y = speed(y, len(y) / (SR - 400))
            bed = None
            if k % 3 == 1 and beds:
                bed = norm(random.choice(beds), random.uniform(0.03, 0.15))
            y = place(y, SR, bed)
            if k % 4 == 2 and len(beds) >= 3:  # 발표장 웅성거림 위에서 부르기
                y = [v + e for v, e in zip(y, babble(beds, len(y)))]
            if k % 5 == 3:  # 강당 울림
                y = room(y)[:len(y)]
            if k % 2 == 0:
                y = [v + e for v, e in zip(y, noise(len(y), random.uniform(0.001, 0.02), k % 4 == 0))]
            if esc_w and (k % 2 == 1 if s == "rec" else k % 4 == 1):  # 내 녹음은 절반, 나머지는 1/4을 실제 소음 위에서
                y = esc_mix(y)
            save("kibaya", y)
    for s, x in src["other"]:
        w = trim(x)
        if not w:
            continue
        for k in range(max(1, a.aug // 2) * (2 if s in ("rec", "kiba") else 1)):  # 내 녹음·키바 목소리는 더 많이
            y = norm(w, random.uniform(0.15, 0.9))
            if k % 2 == 1:  # 'other'도 같은 방식으로 바꿔야 '바뀐 소리 = 키바야'로 배우지 않음
                y = speed(y, random.choice([0.86, 0.92, 1.08, 1.15]))
            for c in chunks(y, SR, 2 if s == "kiba" else 3):  # 긴 문장은 1초 조각으로 (조각 수가 쏠림의 원인이었음)
                c = place(c, SR) if len(c) < SR else c
                if k % 2 == 0:
                    c = [v + e for v, e in zip(c, noise(len(c), random.uniform(0.001, 0.02), k % 4 == 0))]
                elif esc_w and random.random() < 0.35:  # 다른 말도 같은 소음 위에 → '소음이 깔리면 키바야'로 배우지 않게
                    c = esc_mix(c)
                save("other", c)
    for i in range(max(150, n["kibaya"] // 4)):
        save("background", noise(SR, random.choice([0.0005, 0.002, 0.008, 0.03]), i % 2 == 0))
    for i in range(max(100, n["kibaya"] // 6)):  # 웅성거림·박수만 있는 소리 (부르지 않았는데 깨지 않게)
        y = babble(beds, SR) if beds and i % 3 else claps(SR)
        if i % 4 == 0:
            y = room(y)[:SR]
        save("other" if i % 3 else "background", y)
    for i in range(max(200, n["kibaya"] // 3)):  # 생활 잡음 (키보드·문·음악·접시·TV 효과음) — 잡음으로 켜지지 않게
        y = thing_noise(SR, i % 5)
        if i % 2:
            y = [v + e for v, e in zip(y, noise(SR, random.uniform(0.001, 0.01), i % 4 == 1))]
        if i % 3 == 0:
            y = room(y)[:SR]
        save("background", y)
    esc = esc_clips({1, 2, 3, 4})  # 실제 생활 소음 (문·유리·TV·음악·발소리 등 40종) — 합성 잡음보다 실제에 가까움
    for j, (_, x) in enumerate(esc):
        for w in loud_windows(x, 2):
            if j % 3 == 0:
                w = room(w)[:SR]
            save("background", norm(w, random.uniform(0.1, 0.9)))
    print("ESC-50 실제 소음:", len(esc), "개 (학습 1~4겹)")
    for _, x in src.get("bg_rec", []):
        for i in range(0, max(1, len(x) - SR), SR // 2):
            save("background", x[i:i + SR])
    # 균형: other·background가 kibaya보다 너무 많으면 무작위로 덜어 냄 (내 녹음 파일은 원본이 data/wake/rec에 그대로 있음)
    for lb, cap in (("other", int(n["kibaya"] * a.ratio)), ("background", int(n["kibaya"] * 1.5))):
        fs = sorted((out / lb).glob("*.wav"))
        if cap > 0 and len(fs) > cap:
            for f in random.sample(fs, len(fs) - cap):
                f.unlink()
            n[lb] = cap
    print("만든 자료:", json.dumps(n, ensure_ascii=False), "→", out)


if __name__ == "__main__":
    main()
