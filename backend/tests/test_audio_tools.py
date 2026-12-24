"""Run from backend/: python -m pytest tests          (no download, no real model)
                      REAL_MODELS=1 python -m pytest tests   (also runs HarmoChrono's real models)
                      REAL_GPU=1 python -m pytest tests      (real models, graphics card against CPU)
"""
import io
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audio_gpu  # noqa: E402
import audio_tools  # noqa: E402

RATE = 44100


class FakeModel:
    """Same surface as HarmoChrono's models: works through the file in 10 ms steps."""
    sample_rate, hop_samples, block_frames = 48000, 480, 1

    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()
        self.started = threading.Event()
        self.enrolled, self.mode, self.seen, self.cleared = None, None, 0, False

    def _step(self, samples):
        self.started.set()
        self.gate.wait(10)
        self.seen += 1

    def _walk(self, src):
        x, rate = sf.read(src, dtype="float32", always_2d=True)
        for _ in range(int(len(x) / rate * 100)):
            self._step(None)
        return x, rate

    def process_file(self, src, vocals, backing):
        x, rate = self._walk(src)
        sf.write(vocals, x * 0.25, rate, subtype="FLOAT")
        sf.write(backing, x * 0.75, rate, subtype="FLOAT")

    def process_file_streaming(self, src, dst):
        x, rate = self._walk(src)
        sf.write(dst, x, rate)

    def set_mode(self, mode):
        self.mode = mode

    def enroll(self, path):
        self.enrolled = sf.info(str(path)).duration

    def clear_enrollment(self):
        self.cleared = True


def tone(seconds=0.5, fmt="WAV"):
    t = np.arange(int(RATE * seconds)) / RATE
    left, right = 0.3 * np.sin(2 * np.pi * 220 * t), 0.3 * np.sin(2 * np.pi * 330 * t)
    out = io.BytesIO()
    sf.write(out, np.column_stack([left, right]), RATE, format=fmt)
    return out.getvalue()


@pytest.fixture
def model():
    return FakeModel()


@pytest.fixture
def client(monkeypatch, model, tmp_path):
    monkeypatch.delenv("AUDIO_STUDIO_GPU", raising=False)
    monkeypatch.setattr(audio_tools, "studio", audio_tools.AudioStudio(load=lambda cls, preset: model))
    monkeypatch.setattr(audio_tools.tempfile, "tempdir", str(tmp_path))
    app = FastAPI()
    app.include_router(audio_tools.router)
    return TestClient(app)


def post(client, data=None, content=None, name="Bài hát.wav", **files):
    return client.post("/api/audio/jobs", data=data or {},
                       files={"file": (name, content if content is not None else tone()), **files})


def wait(client, job_id, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        job = client.get(f"/api/audio/jobs/{job_id}").json()
        if job["status"] not in audio_tools.ACTIVE:
            return job
        time.sleep(0.02)
    raise AssertionError(f"not finished: {job}")


@pytest.mark.parametrize("fmt", ["WAV", "FLAC", "OGG", "MP3"])
def test_separate_gives_two_downloadable_tracks(client, fmt):
    res = post(client, content=tone(fmt=fmt))
    assert res.status_code == 202, res.text
    job = wait(client, res.json()["id"])
    assert (job["status"], job["progress"], job["tracks"]) == ("done", 1.0, ["vocals", "backing"])
    track = client.get(f"/api/audio/jobs/{job['id']}/vocals.wav")
    assert track.headers["content-type"] == "audio/wav"
    assert "B%C3%A0i%20h%C3%A1t%20-%20vocals.wav" in track.headers["content-disposition"]
    assert sf.info(io.BytesIO(track.content)).samplerate == RATE


def test_the_models_own_step_is_put_back(client, model):
    wait(client, post(client).json()["id"])
    assert "_step" not in vars(model)


def test_the_weights_are_pinned():
    class Model:
        from_pretrained = staticmethod(lambda preset, revision=None: (preset, revision))
    assert audio_tools.AudioStudio()._load(Model, "sep_base_48k") == ("sep_base_48k", audio_tools.WEIGHTS)


def test_clean_gives_one_track(client):
    job = wait(client, post(client, {"tool": "clean", "quality": "pro"}).json()["id"])
    assert (job["status"], job["tracks"]) == ("done", ["voice"])


def test_lock_enrolls_the_sample_then_forgets_it(client, model):
    res = post(client, {"tool": "lock", "mode": "mute"}, reference=("me.wav", tone(1)))
    assert wait(client, res.json()["id"])["status"] == "done"
    assert (model.mode, model.enrolled, model.cleared) == ("mute", 1.0, True)


@pytest.mark.parametrize("data,content,why", [
    ({"tool": "nope"}, None, "Unknown tool"),
    ({"tool": "lock", "quality": "pro"}, None, "Unknown tool"),
    ({"tool": "lock"}, None, "needs a short sample"),
    ({"mode": "x"}, None, "keep or mute"),
    ({}, b"not audio", "not audio"),
])
def test_bad_requests_are_refused_and_leave_no_files(client, tmp_path, data, content, why):
    res = post(client, data, content)
    assert res.status_code == 400 and why in res.json()["detail"]
    assert not list(tmp_path.glob("ai-music-*"))


def test_limits(client, tmp_path, monkeypatch):
    monkeypatch.setattr(audio_tools, "MAX_MINUTES", 0.001)
    assert post(client).status_code == 400
    monkeypatch.setattr(audio_tools, "MAX_BYTES", 1000)
    assert post(client).status_code == 413
    assert not list(tmp_path.glob("ai-music-*"))


def test_cancel_stops_a_running_job_and_removes_its_files(client, model, tmp_path):
    model.gate.clear()
    job_id = post(client).json()["id"]
    assert model.started.wait(5)
    assert client.get(f"/api/audio/jobs/{job_id}").json()["status"] == "running"
    assert client.delete(f"/api/audio/jobs/{job_id}").status_code == 200
    assert client.get(f"/api/audio/jobs/{job_id}").status_code == 404
    model.gate.set()
    assert wait(client, post(client).json()["id"])["status"] == "done"      # the worker is free again
    assert model.seen == 1 + 50
    assert len(list(tmp_path.glob("ai-music-*"))) == 1


def test_waiting_uploads_are_limited_and_cancelling_one_frees_its_place(client, model, tmp_path, monkeypatch):
    monkeypatch.setattr(audio_tools, "MAX_ACTIVE", 2)
    model.gate.clear()
    first = post(client).json()["id"]
    assert model.started.wait(5)
    waiting = post(client).json()["id"]
    assert post(client).status_code == 429
    assert len(list(tmp_path.glob("ai-music-*"))) == 2
    client.delete(f"/api/audio/jobs/{waiting}")
    assert len(list(tmp_path.glob("ai-music-*"))) == 1      # gone at once, not when its turn comes
    last = post(client)
    assert last.status_code == 202
    model.gate.set()
    assert wait(client, first)["status"] == wait(client, last.json()["id"])["status"] == "done"


def test_a_failure_is_reported_and_the_next_job_still_runs(client, model, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(FakeModel, "process_file", lambda *a: (_ for _ in ()).throw(RuntimeError("no model")))
        job = wait(client, post(client).json()["id"])
    assert (job["status"], job["error"]) == ("failed", "no model")
    assert wait(client, post(client).json()["id"])["status"] == "done"


def test_only_the_newest_jobs_are_kept(client, tmp_path, monkeypatch):
    monkeypatch.setattr(audio_tools, "KEEP_JOBS", 2)
    ids = []
    for _ in range(4):
        ids.append(post(client).json()["id"])
        wait(client, ids[-1])
    assert client.get(f"/api/audio/jobs/{ids[0]}").status_code == 404
    assert client.get(f"/api/audio/jobs/{ids[-1]}").status_code == 200
    assert len(list(tmp_path.glob("ai-music-*"))) == 2


def loads(monkeypatch, on_card):
    """Record which classes are loaded; the graphics card's classes give `on_card`, or raise it."""
    seen = []

    def load(cls, preset):
        seen.append(cls.__name__)
        if not issubclass(cls, audio_gpu._OnCard):
            return FakeModel()
        if isinstance(on_card, Exception):
            raise on_card
        return on_card
    monkeypatch.setattr(audio_tools, "studio", audio_tools.AudioStudio(load=load))
    monkeypatch.setattr(audio_gpu, "installed", lambda: True)
    monkeypatch.setattr(audio_gpu, "card", audio_gpu.Turns())
    return seen


def test_the_card_is_used_only_when_asked_for_and_only_for_tested_models(client, monkeypatch):
    seen = loads(monkeypatch, FakeModel())
    wait(client, post(client).json()["id"])
    monkeypatch.setenv("AUDIO_STUDIO_GPU", "1")
    wait(client, post(client).json()["id"])
    wait(client, post(client, {"tool": "clean"}).json()["id"])
    assert seen == ["MusicSeparator", "GpuMusicSeparator", "VoiceIsolator"]


@pytest.mark.parametrize("while_running", [False, True])
def test_an_error_on_the_card_falls_back_to_the_cpu(client, monkeypatch, while_running):
    class Broken(FakeModel):
        def _step(self, samples):
            raise RuntimeError("device removed")
    seen = loads(monkeypatch, Broken() if while_running else RuntimeError("DirectML is not available"))
    monkeypatch.setenv("AUDIO_STUDIO_GPU", "1")
    job = wait(client, post(client).json()["id"])
    assert (job["status"], job["tracks"]) == ("done", ["vocals", "backing"])
    assert seen == ["GpuMusicSeparator", "MusicSeparator"]


def test_without_the_packages_the_cpu_is_used_and_no_turn_is_waited_for(client, monkeypatch):
    seen = loads(monkeypatch, FakeModel())
    monkeypatch.setenv("AUDIO_STUDIO_GPU", "1")
    monkeypatch.setattr(audio_gpu, "installed", lambda: False)
    with audio_gpu.card.turn(audio_tools.Job(*"abcdef"), audio_tools.Cancelled):
        assert wait(client, post(client).json()["id"])["status"] == "done"
    assert seen == ["MusicSeparator"]


def test_turns_are_in_order_of_arrival():
    card, order, threads = audio_gpu.Turns(), [], []
    jobs = [audio_tools.Job(*"abcdef") for _ in range(4)]

    def work(n):
        with card.turn(jobs[n], audio_tools.Cancelled):
            order.append(n)
    with card.turn(audio_tools.Job(*"abcdef"), audio_tools.Cancelled):
        for n in range(4):
            threads.append(threading.Thread(target=work, args=(n,)))
            threads[-1].start()
            while not jobs[n].waiting:
                time.sleep(0.01)
    for t in threads:
        t.join(5)
    assert order == [0, 1, 2, 3] and not any(j.waiting for j in jobs) and not card._line


def test_cancelling_on_the_card_does_not_start_over_on_the_cpu(client, model, monkeypatch, tmp_path):
    seen = loads(monkeypatch, model)
    monkeypatch.setenv("AUDIO_STUDIO_GPU", "1")
    model.gate.clear()
    job_id = post(client).json()["id"]
    assert model.started.wait(5)
    client.delete(f"/api/audio/jobs/{job_id}")
    model.gate.set()
    audio_tools.studio._pool.shutdown(wait=True)
    assert seen == ["GpuMusicSeparator"]
    assert not list(tmp_path.glob("ai-music-*"))


@pytest.mark.skipif(not os.getenv("REAL_GPU"), reason="needs requirements-gpu.txt and the real models")
@pytest.mark.parametrize("tool,quality", [("separate", "base"), ("separate", "pro"), ("clean", "pro")])
def test_the_card_gives_the_cpus_sound(tool, quality):
    cls, preset = audio_tools.MODELS[tool][quality]
    t = np.arange(48000) / 48000
    noise = np.random.default_rng(0).standard_normal(len(t))
    x = (0.2 * np.sin(2 * np.pi * 220 * t) * (np.sin(2 * np.pi * 3 * t) > 0) + 0.02 * noise).astype(np.float32)
    card, cpu = (np.stack(c.from_pretrained(preset, revision=audio_tools.WEIGHTS).process_array(x))
                 for c in (audio_gpu.on_card(cls), cls))
    # the CPU's int8 file rounds, the card's floats do not
    assert np.abs(card - cpu).max() < 0.02
    assert np.corrcoef(card.ravel(), cpu.ravel())[0, 1] > 0.99


@pytest.mark.skipif(not os.getenv("REAL_MODELS"), reason="downloads the real models")
def test_real_models(client, monkeypatch):
    monkeypatch.setattr(audio_tools, "studio", audio_tools.AudioStudio())
    source = tone(2)
    ids = {
        "separate": post(client, content=source).json()["id"],
        "clean": post(client, {"tool": "clean"}, source).json()["id"],
        "lock": post(client, {"tool": "lock"}, source, reference=("me.wav", tone(2))).json()["id"],
    }
    for tool, job_id in ids.items():
        job = wait(client, job_id, 120)
        assert job["status"] == "done", (tool, job)

    def read(tool, track):
        return sf.read(io.BytesIO(client.get(f"/api/audio/jobs/{ids[tool]}/{track}.wav").content))[0]

    original = sf.read(io.BytesIO(source))[0]
    # the two stems must add up to the song again
    assert np.allclose(read("separate", "vocals") + read("separate", "backing"), original, atol=1e-4)
    assert len(read("clean", "voice")) == len(read("lock", "voice")) == len(original)
