"""내 목소리에만 반응 (app/spk.py, /v1/wake/verify): 준비 전엔 막지 않고, 준비되면 기준값으로 가름."""
import asyncio
import io
import os
import wave

os.environ.setdefault("ANTHROPIC_API_KEY", "")
os.environ.setdefault("API_TOKEN", "")
os.environ.setdefault("DB_PATH", "test_air.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.main as m  # noqa: E402
from app import spk  # noqa: E402

client = TestClient(m.app)


def _wav(n=16000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * n)
    return b.getvalue()


@pytest.fixture
def sdir(tmp_path, monkeypatch):
    monkeypatch.setattr(spk, "WAKE_DIR", tmp_path)
    monkeypatch.setattr(spk, "OWNER_DIR", tmp_path / "rec" / "owner")
    monkeypatch.setattr(spk, "CONF", tmp_path / "spk.json")
    monkeypatch.setattr(spk, "CACHE", tmp_path / "spk_owner.json")
    monkeypatch.setattr(m, "WAKE_DIR", tmp_path)
    monkeypatch.setattr(m.settings, "wake_rec", True)
    monkeypatch.setattr(m.settings, "wake_backup", "")
    s = spk.Speaker()
    s._start_at = 1e18  # 테스트 중엔 작업자를 띄우지 않음
    monkeypatch.setattr(spk, "SPK", s)
    return tmp_path, s


def test_not_ready_is_fail_open(sdir):
    r = client.post("/v1/wake/verify", content=_wav())
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["skipped"].startswith("worker")
    assert client.post("/v1/wake/verify", content=b"nope").status_code == 400
    h = client.get("/health").json()["spk"]
    assert h["ready"] is False


def _fake(s, owner_emb, clip_emb):
    s.state = "ready"

    async def ask(req, timeout):
        if "paths" in req:
            return {"embs": [owner_emb for _ in req["paths"]]}
        return {"emb": clip_emb}
    s._ask = ask


def _enroll(d, n=5):
    o = d / "rec" / "owner"
    o.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        (o / f"{i}.wav").write_bytes(_wav(8000))


def test_not_enrolled_is_fail_open(sdir):
    d, s = sdir
    _fake(s, [1.0, 0.0], [0.0, 1.0])
    _enroll(d, 3)
    j = client.post("/v1/wake/verify", content=_wav()).json()
    assert j["ok"] is True and j["skipped"] == "not enrolled" and j["owner_n"] == 3


def test_owner_passes_other_rejected(sdir):
    d, s = sdir
    _enroll(d)
    _fake(s, [1.0, 0.0], [0.9, 0.1])
    j = client.post("/v1/wake/verify", content=_wav()).json()
    assert j["ok"] is True and j["score"] > 0.9 and "skipped" not in j
    assert (d / "spk_owner.json").is_file()
    _fake(s, [1.0, 0.0], [0.1, 0.99])
    j = client.post("/v1/wake/verify", content=_wav()).json()
    assert j["ok"] is False and j["score"] < 0.3
    st = client.get("/v1/wake/verify").json()
    assert st["enrolled"] and st["owner_n"] == 5 and st["last"]["ok"] is False


def test_threshold_and_off_from_conf(sdir):
    d, s = sdir
    _enroll(d)
    _fake(s, [1.0, 0.0], [0.6, 0.8])  # 점수 0.6
    (d / "spk.json").write_text('{"thr": 0.7}')
    assert client.post("/v1/wake/verify", content=_wav()).json()["ok"] is False
    (d / "spk.json").write_text('{"thr": 0.5}')
    assert client.post("/v1/wake/verify", content=_wav()).json()["ok"] is True
    (d / "spk.json").write_text('{"on": false, "thr": 0.99}')
    assert client.post("/v1/wake/verify", content=_wav()).json() == {"ok": True, "skipped": "off", "thr": 0.95}


def test_slow_worker_is_fail_open(sdir):
    d, s = sdir
    _enroll(d)
    _fake(s, [1.0, 0.0], [0.0, 1.0])
    asyncio.run(s.enroll())

    async def slow(req, timeout):
        await asyncio.sleep(3)
    s._ask = slow
    j = client.post("/v1/wake/verify", content=_wav()).json()
    assert j == {"ok": True, "skipped": "timeout"}


def test_owner_label_saved_separately(sdir):
    d, _ = sdir
    r = client.post("/v1/wake/sample?label=owner", content=_wav(8000))
    assert r.status_code == 200 and r.json()["label"] == "owner"
    assert len(list((d / "rec" / "owner").glob("*.wav"))) == 1
    assert not (d / "rec" / "kibaya").exists()


def test_outlier_enrollment_dropped():
    good = [[1.0, 0.0]] * 6
    bad = [[0.0, 1.0]]
    c = spk.centroid(good + bad)
    kept = [e for e in good + bad if spk.cos(e, c) >= 0.35]
    assert len(kept) == 6


def test_account_masked(monkeypatch):
    class K:
        async def account_no(self):
            return "8012345631"
    monkeypatch.setattr(m.market, "kiwoom", K())
    monkeypatch.setattr(m, "_ACCT", {"v": None, "t": 0.0})
    j = client.get("/v1/account").json()
    assert j["connected"] and j["masked"] == "8012-****-31" and "8012345631" not in str(j)


def test_web_spk_gate_off_path_sets_pass():
    """꺼져 있을 때도 spkPass를 세우고 go(): mwFire → spkGate → mwFire 무한 반복으로 모델 호출이 다 죽던 것 (12/10 19시)."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "web" / "voice" / "src" / "ui.js").read_text(encoding="utf-8")
    line = next(ln for ln in src.splitlines() if ln.strip().startswith("if (S.spkPass || !spkOn())"))
    assert "S.spkPass = true" in line and "go()" in line
