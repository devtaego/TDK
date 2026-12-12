"""'키바야' 호출어 모델 자동 개선 루프 (맥에서 백그라운드로).

한 바퀴: 일레븐랩스 목소리 디자인으로 새 목소리를 더 만들고(make_data --design) → 학습 → Core ML로 내보내기
→ 고정 시험셋(첫 바퀴에 얼려 둔 '처음 듣는 목소리')으로 채점 → 지금 모델보다 확실히 나을 때만 교체(백업 먼저).
바퀴마다 목소리 묶음을 늘려 가며, 정한 시각(--until)이 되거나 STOP 파일이 생기면 멈춘다.

    ~/kws-venv/bin/python tools/wake/kws/auto_loop.py --until "2026-12-10 23:00"
    touch data/wake/auto/STOP   # 멈추기

점수: 고정 시험셋에서 '다른 말 오인 3% 이하, 키바 목소리 오인 0%'를 지키는 기준값 중 처음 듣는 키바야를 가장 많이 잡는 값의 잡은 비율.
녹음(data/wake/rec)은 읽기만 하고 지우지 않는다. data/wake는 커밋하지 않는다(사람 목소리).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
WAKE = ROOT / "data" / "wake"
AUTO = WAKE / "auto"
FIXED = AUTO / "fixed"
BACKUP = Path.home() / "Documents" / "KIBA-wake"
sys.path.insert(0, str(Path(__file__).resolve().parent))


def log(msg: str) -> None:
    line = f"[{dt.datetime.now():%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    AUTO.mkdir(parents=True, exist_ok=True)
    with open(AUTO / "loop.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


# 실시간 화면(/app/wake-lab/)용 진행 상태: data/wake/auto/progress.json
P: dict = {"stage": "idle", "detail": "", "round": 0, "design": 0, "epoch": 0, "epochs": 0, "curve": [], "history": [], "best": None,
           "counts": {}, "started": None, "stage_at": None, "until": None, "running": True}


def prog(**kw) -> None:
    P.update(kw)
    P["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    try:
        tmp = AUTO / "progress.json.tmp"
        tmp.write_text(json.dumps(P, ensure_ascii=False), encoding="utf-8")
        tmp.replace(AUTO / "progress.json")
    except Exception:
        pass


EP = re.compile(r"epoch (\d+)/(\d+) loss ([\d.]+) 검증 ([\d.]+)%")
DATA = re.compile(r"자료 kibaya (\d+) other (\d+) background (\d+)")
MADE = re.compile(r"만든 자료: (\{.*\})")
DES = re.compile(r"목소리 디자인: (\d+) 묶음 → 키바야 조각 (\d+) · 다른 말 조각 (\d+)")


def run(cmd: list[str], stage: str) -> bool:
    log("$ " + " ".join(cmd[1:] if len(cmd) > 1 else cmd))
    prog(stage=stage, detail="", stage_at=dt.datetime.now().isoformat(timespec="seconds"))
    pr = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    tail: list[str] = []
    for line in pr.stdout:  # 한 줄씩 읽어 화면에 바로 반영
        line = line.rstrip()
        if not line:
            continue
        tail = (tail + [line])[-6:]
        kw: dict = {"detail": line[:160]}
        if (m := EP.search(line)):
            P["curve"].append({"ep": int(m[1]), "loss": float(m[3]), "val": float(m[4])})
            kw.update(epoch=int(m[1]), epochs=int(m[2]))
        elif (m := DATA.search(line)):
            kw["counts"] = dict(P["counts"], kibaya=int(m[1]), other=int(m[2]), background=int(m[3]))
        elif (m := DES.search(line)):
            kw["counts"] = dict(P["counts"], design_pos=int(m[2]), design_neg=int(m[3]))
        elif (m := MADE.search(line)):
            try:
                kw["counts"] = dict(P["counts"], **json.loads(m[1]))
            except Exception:
                pass
        prog(**kw)
    pr.wait()
    for t in tail:
        log("  " + t[:200])
    return pr.returncode == 0


def noise_set() -> Path:
    """고정 잡음 시험셋 (12/9): 사람 목소리 없는 생활 잡음 300개. 학습 자료와 다른 씨앗으로 한 번 만들고 계속 같은 걸로 채점."""
    d = FIXED / "test_noise"
    if not d.exists() or not any(d.glob("*.wav")):
        import random
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import make_data as md
        random.seed(20261209)
        for i in range(300):
            k = i % 7
            y = md.thing_noise(md.SR, k) if k < 5 else md.claps(md.SR) if k == 5 else md.noise(md.SR, random.choice([0.002, 0.01, 0.05]), i % 2 == 0)
            if i % 3 == 0:
                y = md.room(y)[:md.SR]
            md.write_wav(d / f"{i:05d}.wav", md.norm(y, random.uniform(0.1, 0.8)))
        log(f"고정 잡음 시험셋 만듦 → {d}")
    return d


def real_noise_set() -> Path | None:
    """고정 실제 소음 시험셋: ESC-50 5겹(학습에 안 씀) 400개에서 가장 큰 1초씩."""
    d = FIXED / "test_noise_real"
    if not d.exists() or not any(d.glob("*.wav")):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import make_data as md
        cl = md.esc_clips({5})
        if not cl:
            return None
        for i, (_, x) in enumerate(cl):
            for w in md.loud_windows(x, 1):
                md.write_wav(d / f"{i:04d}.wav", md.norm(w, 0.6))
        log(f"고정 실제 소음 시험셋 만듦 → {d}")
    return d


def owner_dir() -> str:
    """내 목소리 시험셋 이름. test_owner_new(지금 앱 모델 교체 뒤 녹음, 어느 모델도 학습에 못 봄)가 있으면 그것,
    없으면 예전 test_owner (r2가 이 10개로 학습해서 r2 점수가 부풀려짐: 12/9 r3가 1개 차이로 떨어진 원인)."""
    return "test_owner_new" if any((FIXED / "test_owner_new" / "kibaya").glob("*.wav")) else "test_owner"


def owner_noisy_set(name: str | None = None) -> Path | None:
    """고정 '내 목소리 + 실제 소음' 시험셋: 내 녹음 시험셋 × ESC 5겹 소음, SNR 0·5·10dB. 한 번 만들고 계속 같은 걸로."""
    name = name or owner_dir()
    src, d = FIXED / name / "kibaya", FIXED / f"{name}_noisy" / "kibaya"
    if not src.exists() or not any(src.glob("*.wav")):
        return None
    if not d.exists() or not any(d.glob("*.wav")):
        import random
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import make_data as md
        nz = [w for _, x in md.esc_clips({5}) for w in md.loud_windows(x, 1)]
        if not nz:
            return None
        rng = random.Random(20261209)
        for f in sorted(src.glob("*.wav")):
            y = md.read_wav(f)
            sp = max(md.rms(md.trim(y) or y), 1e-4)
            for snr in (0, 5, 10):
                for j in range(2):
                    e = rng.choice(nz)
                    g = sp / max(md.rms(e), 1e-5) / (10 ** (snr / 20))
                    z = [v + g * u for v, u in zip(y, e)]
                    pk = max(abs(v) for v in z)
                    md.write_wav(d / f"{f.stem}_{snr:02d}_{j}.wav", [v * 0.95 / pk for v in z] if pk > 0.95 else z)
        log(f"고정 내 목소리+소음 시험셋 만듦 → {d}")
    return d


def app_thr() -> float:
    try:
        return float(json.loads((WAKE / "KibaWake.json").read_text())["idle"])
    except Exception:
        return 0.6


def score(model: Path) -> dict | None:
    """고정 시험셋 채점. pos=처음 듣는 키바야, neg=다른 말, kiba=키바 자기 목소리."""
    try:
        import coremltools as ct
        from train_kws import load_dir
        m = ct.models.MLModel(str(model), compute_units=ct.ComputeUnit.CPU_ONLY)
        sc = lambda d: np.array([float(np.ravel(m.predict({"audio": x})["kibaya"])[0])
                                 for x in load_dir(FIXED / d).astype(np.float32) / 32768])
        p, n, k = sc("test/kibaya"), sc("test/other"), sc("test_kiba/other")
        z = sc(noise_set().relative_to(FIXED))
        rd = real_noise_set()
        zr = sc(rd.relative_to(FIXED)) if rd else np.zeros(0)
        z = np.concatenate([z, zr])  # 잡음 오인 = 합성 + 실제 소음 합쳐서
        on_name = owner_dir()
        oc = sc(f"{on_name}/kibaya") if (FIXED / on_name / "kibaya").exists() else np.zeros(0)
        od = owner_noisy_set(on_name)
        on = sc(od.relative_to(FIXED)) if od else np.zeros(0)
    except Exception as e:
        log(f"채점 실패 {e}")
        return None
    best = None
    for t in np.round(np.arange(0.30, 0.99, 0.01), 2):
        r, fo, fk, fz = float((p >= t).mean()), float((n >= t).mean()), float((k >= t).mean()), float((z >= t).mean()) if len(z) else 0.0
        # 잡음 오인 0.5% 이하 (12/9: 잡음으로 켜지지 않게), 다른 말 오인 3% 이하, 키바 목소리 오인 0
        if fo <= 0.03 and fk == 0 and fz <= 0.005 and (best is None or r > best["recall"]):
            best = {"thr": float(t), "recall": r, "fa_other": fo, "fa_noise": fz}
    # 앱 기준값 그대로일 때의 성적 (--no-swap-thr로 기준값을 안 바꾸면 이걸로 비교해야 공정)
    t0 = app_thr()
    app = {"thr": t0, "recall": round(float((p >= t0).mean()), 4), "fa_other": round(float((n >= t0).mean()), 4),
           "fa_kiba": round(float((k >= t0).mean()), 4), "fa_noise": round(float((z >= t0).mean()), 4) if len(z) else 0.0,
           "owner": round(float((oc >= t0).mean()), 4) if len(oc) else None,
           "owner_noisy": round(float((on >= t0).mean()), 4) if len(on) else None,
           "owner_noisy0": round(float((on.reshape(-1, 6)[:, :2] >= t0).mean()), 4) if len(on) and len(on) % 6 == 0 else None,
           "owner_hi": round(float((on >= 0.9).mean()), 4) if len(on) else None, "owner_set": on_name, "owner_n": int(len(oc))}
    if best is None:
        return {"recall": 0.0, "n": [len(p), len(n), len(k)], "app": app}
    # solo(받아쓰기 확인 없이 깨는 기준): 다른 말·키바 목소리 오인이 모두 0인 가장 낮은 값, 기준값+0.08 이상
    solo = next((float(t) for t in np.round(np.arange(best["thr"], 0.99, 0.01), 2) if (n >= t).mean() == 0 and (k >= t).mean() == 0 and (len(z) == 0 or (z >= t).mean() == 0)), 0.97)
    best.update({"solo": round(min(0.92, max(solo, best["thr"] + 0.08)), 2),  # 상한 0.92: 0.96이면 실사용 깨움이 거의 막힘(12/9 20시, 두 창+받아쓰기 글자 조건이 소음을 막음)
                  "n": [len(p), len(n), len(k)],
                 "kiba_max": round(float(k.max()) if len(k) else 0, 3), "noise_max": round(float(z.max()) if len(z) else 0, 3), "n_noise": len(z),
                 "fa_real": round(float((zr >= best["thr"]).mean()), 4) if len(zr) else None, "app": app})
    return best


def promote(model: Path, sc: dict, keep_thr: bool = False) -> None:
    ts = f"{dt.datetime.now():%Y%m%d-%H%M}"
    BACKUP.mkdir(parents=True, exist_ok=True)
    for name in ("KibaWake.mlmodel", "KibaWake.json"):
        src = WAKE / name
        if src.exists():
            shutil.copy2(src, BACKUP / f"{Path(name).stem}-before-auto-{ts}{Path(name).suffix}")
    shutil.copy2(model, WAKE / "KibaWake.mlmodel")
    shutil.copy2(model, BACKUP / f"KibaWake-auto-{ts}.mlmodel")
    if keep_thr:  # 기준값(KibaWake.json)은 그대로, 모델만
        log(f"교체함 → 모델만 (기준값 그대로, 백업 {BACKUP})")
        return
    thr = sc["thr"]
    j = {"idle": round(thr, 2), "talk": round(min(0.95, thr + 0.1), 2), "solo": sc["solo"]}
    (WAKE / "KibaWake.json").write_text(json.dumps(j), encoding="utf-8")
    log(f"교체함 → KibaWake.json {j} (백업 {BACKUP})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default="2026-12-10 23:00", help="이 시각 이후엔 새 바퀴를 시작하지 않음 (발표 중 모델이 바뀌지 않게)")
    ap.add_argument("--start", type=int, default=40, help="첫 바퀴 목소리 디자인 묶음 수")
    ap.add_argument("--step", type=int, default=20, help="바퀴마다 늘릴 묶음 수")
    ap.add_argument("--max-design", type=int, default=200)
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--margin", type=float, default=0.02, help="이만큼 더 잡아야 교체")
    ap.add_argument("--rec-reps", type=int, default=0, help="make_data로 넘김: 내 녹음 키바야 벌 수")
    ap.add_argument("--pos-esc-snr", default="", help="make_data로 넘김: 양성에 실제 소음 SNR 범위, 예 0,10")
    ap.add_argument("--rec-holdout", type=int, default=0, help="make_data로 넘김: 내 녹음 시험용 개수")
    ap.add_argument("--rec-holdout-new", type=int, default=0,
                    help="make_data로 넘김: r2 교체(12/9 19:49) 뒤 녹음 중 새 시험용 개수 → owner-gate가 test_owner_new로 비교")
    ap.add_argument("--no-swap-thr", action="store_true", help="교체 때 KibaWake.json 기준값은 그대로 두고 모델만")
    ap.add_argument("--owner-gate", action="store_true",
                    help="교체 조건(앱 기준값에서): 키바 목소리 0, 다른 말 ≤ max(1%%, 지금), 잡음 ≤0.5%%, recall ≥ 지금, 내 목소리+소음 > 지금")
    ap.add_argument("--py", default=str(ROOT / ".venv" / "bin" / "python"), help="make_data.py를 돌릴 파이썬")
    a = ap.parse_args()
    until = dt.datetime.strptime(a.until, "%Y-%m-%d %H:%M")
    AUTO.mkdir(parents=True, exist_ok=True)
    state_f = AUTO / "state.json"
    st = json.loads(state_f.read_text()) if state_f.exists() else {"round": 0, "design": a.start, "best": None}
    kpy = sys.executable
    prog(started=dt.datetime.now().isoformat(timespec="seconds"), until=a.until, history=st.get("history", []), best=st["best"], running=True)
    # 채점 기준이 바뀌면(12/9 잡음 시험 추가) 지금 앱 모델을 새 기준으로 다시 채점해서 공정하게 비교
    if FIXED.exists() and st.get("best") and ("fa_noise" not in st["best"] or ("fa_real" not in st["best"] and real_noise_set())) and (WAKE / "KibaWake.mlmodel").exists():
        sc0 = score(WAKE / "KibaWake.mlmodel")
        if sc0:
            st["best"] = sc0
            st.setdefault("history", []).append({"round": "재채점", "design": 0, "promoted": True, "at": f"{dt.datetime.now():%H:%M}", **sc0})
            state_f.write_text(json.dumps(st, ensure_ascii=False, indent=1))
            log(f"잡음 시험 넣고 지금 모델 다시 채점 {sc0}")
        prog(best=st["best"], history=st.get("history", []))

    cur_app: dict = {}
    while True:
        if (AUTO / "STOP").exists():
            log("STOP 파일 → 멈춤"); break
        if dt.datetime.now() >= until:
            log(f"{a.until} 지남 → 멈춤"); break
        r, nd = st["round"], min(st["design"], a.max_design)
        log(f"=== {r}바퀴: 목소리 디자인 {nd}묶음 ===")
        prog(round=r, design=nd, epoch=0, epochs=a.epochs, curve=[], history=st.get("history", []), best=st["best"])
        free = shutil.disk_usage(str(WAKE)).free / 1e9
        if free < 3:  # 자료가 2GB 가까이 되므로, 꽉 차서 서버·앱까지 멈추지 않게 (12/9 18:29)
            log(f"저장 공간 {free:.1f}GB < 3GB → 멈춤"); prog(stage="stopped", detail=f"저장 공간 부족 {free:.1f}GB"); break
        extra = (["--eleven-cache-only"] if a.step == 0 else []) + (["--rec-reps", str(a.rec_reps)] if a.rec_reps else []) \
            + (["--pos-esc-snr", a.pos_esc_snr] if a.pos_esc_snr else []) + (["--rec-holdout", str(a.rec_holdout)] if a.rec_holdout else []) \
            + (["--rec-holdout-new", str(a.rec_holdout_new)] if a.rec_holdout_new else [])
        if not run([a.py, "tools/wake/make_data.py", "--eleven-voices", "45", "--design", str(nd), "--seed", "7"] + extra, "data"):
            log("자료 만들기 실패 → 멈춤"); break
        if not FIXED.exists():  # 첫 바퀴의 시험셋을 얼려 두고 이후 모든 바퀴를 같은 시험으로 비교 (시험 목소리는 학습에 안 들어감)
            for d in ("test", "test_kiba"):
                shutil.copytree(WAKE / d, FIXED / d)
            log(f"고정 시험셋 만듦 → {FIXED}")
            cur = WAKE / "KibaWake.mlmodel"
            st["best"] = score(cur) if cur.exists() else None
            log(f"지금 모델 점수 {st['best']}")
            if st["best"]:
                st.setdefault("history", []).append({"round": "지금", "design": 0, "promoted": True, "at": f"{dt.datetime.now():%H:%M}", **st["best"]})
            prog(best=st["best"], history=st.get("history", []))
        out = AUTO / f"r{r}.mlmodel"
        if not run([kpy, "tools/wake/kws/train_kws.py", "--data", "data/wake", "--out", str(out), "--epochs", str(a.epochs), "--seed", str(r)], "train"):
            log("학습 실패 → 다음 바퀴")
        elif run([kpy, "tools/wake/kws/export_kws.py", str(out.with_suffix(".pt")), str(out), "data/wake"], "export"):
            prog(stage="score", detail="고정 시험셋 채점 중")
            sc = score(out)
            log(f"{r}바퀴 점수 {sc} / 지금 최고 {st['best']}")
            best_r = (st["best"] or {}).get("recall", 0.0)
            up = bool(sc and sc.get("recall", 0) >= best_r + a.margin and sc.get("recall", 0) >= 0.85)
            if a.owner_gate:
                if cur_app and cur_app.get("owner_set") != owner_dir():
                    cur_app.clear()  # 시험셋이 바뀌면(test_owner_new가 생김) 지금 모델도 새 시험으로 다시 채점
                if not cur_app:  # 지금 앱 모델을 같은 잣대(앱 기준값·내 목소리 시험)로 먼저 채점
                    c0 = score(WAKE / "KibaWake.mlmodel") if (WAKE / "KibaWake.mlmodel").exists() else None
                    cur_app.update((c0 or {}).get("app") or {})
                    log(f"지금 모델(앱 기준값) {cur_app}")
                n_ = (sc or {}).get("app") or {}
                up = bool(n_ and cur_app and n_["fa_kiba"] == 0 and n_["fa_other"] <= max(0.01, cur_app.get("fa_other", 0))
                          and n_["fa_noise"] <= 0.005 and n_["recall"] >= cur_app.get("recall", 0)
                          and (n_.get("owner_noisy") or 0) > (cur_app.get("owner_noisy") or 0))
                log(f"내 목소리 기준 교체 판단 {up}: 새 {n_} / 지금 {cur_app}")
            if up:
                prog(stage="promote", detail="새 모델로 교체 중")
                promote(out, sc, a.no_swap_thr)
                if a.owner_gate:
                    cur_app.clear(); cur_app.update(sc["app"])
                st["best"] = sc
            st.setdefault("history", []).append({"round": r, "design": nd, "promoted": up, "at": f"{dt.datetime.now():%H:%M}", **(sc or {})})
            prog(history=st["history"], best=st["best"])
        st["round"] = r + 1
        st["design"] = nd + a.step if nd < a.max_design else nd
        state_f.write_text(json.dumps(st, ensure_ascii=False, indent=1))
        if nd >= a.max_design and r > 0 and st["design"] == nd:
            log("목소리 묶음 상한 도달: 학습 시드만 바꿔 계속")


if __name__ == "__main__":
    try:
        main()
    finally:
        prog(stage="stopped", running=False)
