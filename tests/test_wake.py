import importlib.util
import io
import math
import os
import wave
from pathlib import Path

os.environ.setdefault("ANTHROPIC_API_KEY", "")
os.environ.setdefault("API_TOKEN", "")
os.environ.setdefault("DB_PATH", "test_air.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.main as m  # noqa: E402

client = TestClient(m.app)


def _wav(n=8000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * n)
    return b.getvalue()


@pytest.fixture
def wdir(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "WAKE_DIR", tmp_path)
    monkeypatch.setattr(m.settings, "wake_rec", True)
    monkeypatch.setattr(m.settings, "wake_backup", str(tmp_path / "bk"))
    return tmp_path


def test_model_missing_then_served(wdir):
    assert client.get("/v1/wake/model").status_code == 404
    assert client.get("/health").json()["wake_model"] is False
    (wdir / "KibaWake.mlmodel").write_bytes(b"model")
    r = client.get("/v1/wake/model")
    assert r.status_code == 200 and r.content == b"model" and r.headers["x-wake-ver"]
    assert client.get("/health").json()["wake_model"] is True


def test_sample_saves_and_counts(wdir):
    r = client.post("/v1/wake/sample?label=kibaya", content=_wav(), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200 and r.json()["count"] == 1
    assert len(list((wdir / "rec" / "kibaya").glob("*.wav"))) == 1
    assert len(list((wdir / "bk" / "rec" / "kibaya").glob("*.wav"))) == 1
    assert client.get("/v1/wake/sample").json() == {"kibaya": 1, "other": 0, "background": 0, "owner": 0, "model": False}


def test_sample_rejects(wdir, monkeypatch):
    assert client.post("/v1/wake/sample?label=../x", content=_wav()).status_code == 400
    assert client.post("/v1/wake/sample?label=other", content=b"nope").status_code == 400
    monkeypatch.setattr(m.settings, "wake_rec", False)
    assert client.post("/v1/wake/sample?label=other", content=_wav()).status_code == 403
    assert not (wdir / "rec").exists()


def _md():
    p = Path(__file__).resolve().parents[1] / "tools" / "wake" / "make_data.py"
    spec = importlib.util.spec_from_file_location("wake_make_data", p)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_make_data_trim_place():
    md = _md()
    x = [0.0] * 4000 + [0.5 * math.sin(i / 5) for i in range(6000)] + [0.0] * 4000
    t = md.trim(x)
    assert 6000 <= len(t) < 8000
    y = md.place(t, 16000)
    assert len(y) == 16000 and max(abs(v) for v in y) > 0.4


def test_make_data_speed_chunks():
    md = _md()
    x = [0.3] * 16000
    assert len(md.speed(x, 1.25)) == 12800 and len(md.speed(x, 0.8)) == 20000
    cs = md.chunks([0.0] * 48000, 16000, 3)
    assert len(cs) == 3 and all(len(c) == 16000 for c in cs)
    assert md.chunks([0.0] * 9000, 16000, 3) == [[0.0] * 9000]


def test_new_owner_holdout_picks_only_recordings_after_swap(tmp_path):
    """12/9: owner-gate가 r2가 학습한 예전 녹음으로 비교해 r2가 부풀려지던 것. r2 교체 뒤 녹음만 새 시험으로, 한 번 고르면 고정."""
    import datetime as dt
    md = _md()
    rec = tmp_path / "rec"
    rec.mkdir()
    cut = dt.datetime(2026, 12, 9, 19, 49).timestamp()
    own = []
    for i in range(12):
        f = rec / f"k{i:02d}.wav"
        f.write_bytes(b"")
        t = cut - 3600 + i * 600  # 앞 6개는 교체 전(…19:39), 뒤 6개는 교체 뒤
        os.utime(f, (t, t))
        own.append(f)
    fixed = tmp_path / "fixed"
    got = md.pick_new_holdout(own, 3, "2026-12-09 19:49", fixed)
    assert len(got) == 3 and all(f.stat().st_mtime > cut for f in got)
    fixed.mkdir()
    for f in got:
        (fixed / f.name).write_bytes(b"")
    assert md.pick_new_holdout(own, 5, "2026-12-09 19:49", fixed) == got  # 한 번 고른 시험 파일은 그대로
