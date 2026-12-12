"""내 목소리에만 반응 (12/10): '키바야'로 깨기 직전 앱이 보낸 최근 2~3초 소리가 등록한 사람 목소리인지 확인한다.

- 목소리 특징은 tools/wake/spk_worker.py(speechbrain ECAPA)가 상주 하위 프로세스로 뽑는다. 서버 venv에는 torch가 필요 없다.
- 등록 목소리: 설정 › "키바야" 목소리 녹음 › '내 목소리 등록'으로 저장한 data/wake/rec/owner/*.wav 의 평균 (5개 이상일 때).
  학습용 rec/kibaya에는 팀원 녹음이 섞일 수 있어 쓰지 않는다.
- 기준값: data/wake/spk.json {"on": true, "thr": 0.30} (tools/wake/spk_eval.py로 정함).
- 준비가 안 됐거나(설치 전·등록 전) 확인이 늦거나 실패하면 막지 않는다(fail-open): 시연 중 키바가 아예 안 깨는 일은 없게.
- 소리는 저장하지 않는다.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from pathlib import Path

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
WAKE_DIR = ROOT / "data" / "wake"
OWNER_DIR = WAKE_DIR / "rec" / "owner"
CONF = WAKE_DIR / "spk.json"
CACHE = WAKE_DIR / "spk_owner.json"
WORKER = ROOT / "tools" / "wake" / "spk_worker.py"
MIN_OWNER = 5
DEFAULT_THR = 0.30


def conf() -> dict:
    try:
        j = json.loads(CONF.read_text(encoding="utf-8"))
    except Exception:
        j = {}
    thr = j.get("thr", DEFAULT_THR)
    try:
        thr = float(thr)
    except (TypeError, ValueError):
        thr = DEFAULT_THR
    return {"on": j.get("on", True) is not False, "thr": min(0.95, max(0.0, thr))}


def python_bin() -> str | None:
    for p in (os.getenv("SPK_PYTHON", ""), "~/spk-venv/bin/python", "~/kws-venv/bin/python"):
        if p and Path(p).expanduser().is_file():
            return str(Path(p).expanduser())
    return None


def owner_files() -> list[Path]:
    return sorted(OWNER_DIR.glob("*.wav")) if OWNER_DIR.is_dir() else []


def _sig(files: list[Path]) -> str:
    return "|".join(f"{f.name}:{f.stat().st_size}" for f in files)


def cos(a: list[float], b: list[float]) -> float:
    s = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1e-9
    nb = math.sqrt(sum(y * y for y in b)) or 1e-9
    return s / (na * nb)


def centroid(embs: list[list[float]]) -> list[float] | None:
    embs = [e for e in embs if e]
    if not embs:
        return None
    c = [sum(col) / len(embs) for col in zip(*embs)]
    n = math.sqrt(sum(x * x for x in c)) or 1e-9
    return [x / n for x in c]


class Speaker:
    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.state = "off"  # off · starting · ready · error
        self.error = ""
        self.owner: list[float] | None = None
        self.owner_n = 0
        self.owner_sig = ""
        self._lock = asyncio.Lock()
        self._id = 0
        self._start_at = 0.0
        self.last: dict | None = None

    def status(self) -> dict:
        c = conf()
        return {"on": c["on"], "thr": c["thr"], "worker": self.state, "error": self.error or None,
                "owner_n": len(owner_files()), "enrolled": self.owner is not None, "min_owner": MIN_OWNER,
                "last": self.last}

    async def start(self) -> None:
        if self.state in ("starting", "ready") or time.time() - self._start_at < 60:
            return
        self._start_at = time.time()
        import sys
        if os.getenv("KIBA_SPK") == "0" or ("pytest" in sys.modules and os.getenv("KIBA_SPK") != "1"):
            self.state, self.error = "off", "disabled"
            return
        py = python_bin()
        if not py:
            self.state, self.error = "error", "no python (SPK_PYTHON·~/kws-venv)"
            return
        self.state, self.error = "starting", ""
        try:
            self.proc = await asyncio.create_subprocess_exec(
                py, str(WORKER), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, cwd=str(ROOT), limit=4 * 1024 * 1024)
            line = await asyncio.wait_for(self.proc.stdout.readline(), timeout=180)
            j = json.loads(line or b"{}")
        except Exception as e:
            j = {"ready": False, "error": f"{type(e).__name__}: {e}"}
        if not j.get("ready"):
            self.state, self.error = "error", str(j.get("error") or "worker exited")[:300]
            log.warning("화자 확인 작업자 실패: %s", self.error)
            await self.stop()
            self.state = "error"
            return
        self.state = "ready"
        log.info("화자 확인 작업자 준비")
        await self.enroll()

    async def stop(self) -> None:
        p, self.proc = self.proc, None
        if p and p.returncode is None:
            try:
                p.kill()
                await p.wait()
            except Exception:
                pass
        self.state = "off"

    async def _ask(self, req: dict, timeout: float) -> dict | None:
        if self.state != "ready" or not self.proc or self.proc.returncode is not None:
            if self.proc and self.proc.returncode is not None:
                self.state, self.error = "error", f"worker exited {self.proc.returncode}"
            return None
        async with self._lock:
            self._id += 1
            req = {**req, "id": self._id}
            try:
                self.proc.stdin.write((json.dumps(req) + "\n").encode())
                await self.proc.stdin.drain()
                while True:  # 앞선 요청이 시간 초과로 남긴 답은 건너뜀
                    line = await asyncio.wait_for(self.proc.stdout.readline(), timeout=timeout)
                    if not line:
                        self.state, self.error = "error", "worker closed"
                        return None
                    try:
                        j = json.loads(line)
                    except ValueError:  # 라이브러리 안내 문구 등
                        continue
                    if j.get("id") == self._id:
                        return j
            except asyncio.TimeoutError:
                return None
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"[:200]
                return None

    async def enroll(self, force: bool = False) -> bool:
        files = owner_files()
        if len(files) < MIN_OWNER:
            self.owner, self.owner_n = None, 0
            return False
        sig = _sig(files)
        if not force and self.owner is not None and sig == self.owner_sig:
            return True
        try:
            c = json.loads(CACHE.read_text(encoding="utf-8"))
            if not force and c.get("sig") == sig and c.get("emb"):
                self.owner, self.owner_n, self.owner_sig = c["emb"], c.get("n", len(files)), sig
                return True
        except Exception:
            pass
        j = await self._ask({"paths": [str(f) for f in files]}, timeout=120)
        if not j or not j.get("embs"):
            return False
        embs = [e for e in j["embs"] if e]
        cen = centroid(embs)
        if cen is None:
            return False
        # 등록 녹음 중 다른 사람 소리·잡음이 섞인 것은 빼고 다시 평균 (중심과 너무 먼 것)
        good = [e for e in embs if cos(e, cen) >= 0.35] or embs
        cen = centroid(good)
        self.owner, self.owner_n, self.owner_sig = cen, len(good), sig
        try:
            CACHE.write_text(json.dumps({"sig": sig, "n": len(good), "emb": [round(x, 5) for x in cen]}), encoding="utf-8")
        except OSError:
            pass
        log.info("화자 등록: %d개 중 %d개 사용", len(embs), len(good))
        return True

    async def verify(self, wav: bytes, timeout: float = 1.2) -> dict:
        import base64
        c = conf()
        if not c["on"]:
            return {"ok": True, "skipped": "off", "thr": c["thr"]}
        if self.state != "ready":
            asyncio.create_task(self.start())
            return {"ok": True, "skipped": "worker " + self.state, "thr": c["thr"]}
        if self.owner is None or _sig(owner_files()) != self.owner_sig:
            if not await self.enroll():
                return {"ok": True, "skipped": "not enrolled", "thr": c["thr"], "owner_n": len(owner_files())}
        t0 = time.time()
        j = await self._ask({"wav_b64": base64.b64encode(wav).decode()}, timeout=timeout)
        ms = int((time.time() - t0) * 1000)
        if not j or not j.get("emb"):
            return {"ok": True, "skipped": "timeout" if j is None else (j.get("error") or "short"), "thr": c["thr"], "ms": ms}
        s = cos(j["emb"], self.owner)
        ok = s >= c["thr"]
        self.last = {"score": round(s, 3), "ok": ok, "at": int(time.time())}
        return {"ok": ok, "score": round(s, 3), "thr": c["thr"], "ms": ms}


SPK = Speaker()
