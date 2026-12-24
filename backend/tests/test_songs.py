import io
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pretty_midi
import pytest
import soundfile as sf
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import ace_program  # noqa: E402
import audio_tools  # noqa: E402
import songs  # noqa: E402
from fake_ace import make_app  # noqa: E402


@pytest.fixture
def start(monkeypatch, tmp_path):
    """Start the stand-in engine on a real port, and give a client of our API that uses it."""
    servers = []
    monkeypatch.setattr(songs, "POLL_SECONDS", 0.02)
    monkeypatch.setattr(audio_tools.tempfile, "tempdir", str(tmp_path))

    def go(online=True, **options):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        engine = make_app(**options)
        if online:
            server = uvicorn.Server(uvicorn.Config(engine, host="127.0.0.1", port=port, log_level="warning"))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            servers.append((server, thread))
            while not server.started:
                time.sleep(0.01)
        monkeypatch.setattr(songs, "maker", songs.SongMaker(songs.Engine(f"http://127.0.0.1:{port}")))
        app = FastAPI()
        app.include_router(songs.router)
        client = TestClient(app)
        client.engine = engine.state
        return client

    yield go
    for server, thread in servers:
        server.should_exit = True
        thread.join(5)


def song(seconds=2, fmt="WAV"):
    out = io.BytesIO()
    sf.write(out, 0.3 * np.sin(np.arange(int(44100 * seconds)) / 20), 44100, format=fmt)
    return out.getvalue()


def post(client, data=None, **request):
    files = {"file": ("My Song.flac", data)} if data else None
    return client.post("/api/songs/jobs", data={"request": json.dumps(request)}, files=files)


def finish(client, res):
    assert res.status_code == 202, res.text
    for _ in range(500):
        job = client.get(f"/api/songs/jobs/{res.json()['id']}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    raise AssertionError("the job never ended")


def test_create_plans_with_the_language_model_then_makes_every_version(start):
    client = start()
    job = finish(client, post(client, caption="uplifting trance", bpm=138, key="A minor", duration=12, variations=2, seed=7))
    assert job["status"] == "done", job["error"]
    assert job["tracks"] == ["version-1", "version-2"]
    assert job["info"]["bpm"] == 138 and job["info"]["key"] == "A minor"
    (_, asked, _), (_, made, _) = client.engine.calls
    assert asked["lyrics"] == "[Instrumental]" and asked["duration"] == 12 and asked["seed"] == 7
    assert made["audio_codes"] == "1,2,3" and made["synth_model"] == "acestep-v15-turbo"
    res = client.get(f"/api/songs/jobs/{job['id']}/version-2.wav")
    info = sf.info(io.BytesIO(res.content))
    assert (info.duration, info.subtype) == (12, "PCM_24")


def test_create_without_the_language_model_goes_straight_to_the_music(start):
    client = start(lm=False)
    assert finish(client, post(client, caption="deep house", duration=10))["status"] == "done"
    assert [c[0] for c in client.engine.calls] == ["synth"]
    res = post(client, caption="deep house", instrumental=False)
    assert res.status_code == 400 and "lyrics" in res.json()["detail"]


@pytest.mark.parametrize("request_, sent", [
    ({"task": "remix", "strength": 0.3}, {"task_type": "cover-nofsq", "audio_cover_strength": 0.3}),
    ({"task": "repair", "start": 0.5, "end": 1.5}, {"task_type": "repaint", "repainting_start": 0.5, "repainting_end": 1.5}),
    ({"task": "extend", "extra": 5}, {"task_type": "repaint", "repainting_start": 2, "repainting_end": 7}),
])
def test_tasks_with_a_source(start, request_, sent):
    client = start()
    job = finish(client, post(client, song(fmt="FLAC"), caption="house", **request_))
    assert job["status"] == "done", job["error"]
    (kind, asked, audio), = client.engine.calls
    assert kind == "synth" and sent.items() <= asked.items()
    assert sf.info(io.BytesIO(audio["audio"])).format == "WAV"      # the engine cannot read FLAC
    assert ("ref_audio" in audio) == (request_["task"] == "remix")
    res = client.get(f"/api/songs/jobs/{job['id']}/version-1.wav")
    assert sf.info(io.BytesIO(res.content)).duration == (7 if request_["task"] == "extend" else 2)


def test_analyse(start):
    client = start()
    job = finish(client, post(client, song(), task="analyse"))
    assert job["status"] == "done" and job["tracks"] == []
    assert job["info"] == {"bpm": 138, "key": "F# minor", "time": "4", "caption": "melodic trance"}
    client = start(lm=False)
    assert post(client, song(), task="analyse").status_code == 400


def test_engine_not_running(start):
    client = start(online=False)
    assert client.get("/api/songs/engine").json()["online"] is False
    res = post(client, caption="house")
    assert res.status_code == 503 and "not running" in res.json()["detail"]


def test_engine_failure_is_reported(start):
    client = start(fail=True)
    job = finish(client, post(client, caption="house"))
    assert job["status"] == "failed" and "ace-server window" in job["error"]


def test_cancel_reaches_the_engine_and_removes_the_files(start, tmp_path):
    client = start(seconds=30)
    job = post(client, song(), task="remix", caption="house").json()
    while not client.engine.jobs:
        time.sleep(0.01)
    assert client.delete(f"/api/songs/jobs/{job['id']}").status_code == 200
    for _ in range(200):
        if not list(tmp_path.glob("ai-music-song-*")):
            break
        time.sleep(0.02)
    assert not list(tmp_path.glob("ai-music-song-*"))
    assert all(j["cancelled"] for j in client.engine.jobs.values())


@pytest.mark.parametrize("request_, data", [
    ({"caption": " "}, None),
    ({"caption": "x", "key": "H major"}, None),
    ({"caption": "x", "variations": 99}, None),
    ({"task": "remix", "caption": "x"}, None),
    ({"task": "remix", "caption": "x"}, b"not audio"),
    ({"task": "repair", "caption": "x", "start": 1, "end": 1}, song()),
    ({"task": "repair", "caption": "x", "start": 1, "end": 60}, song()),
    ({"task": "remix", "caption": "x", "instrumental": False}, song()),
])
def test_bad_requests_leave_nothing_behind(start, tmp_path, request_, data):
    client = start()
    res = post(client, data, **request_)
    assert res.status_code == 400 and res.json()["detail"]
    assert not list(tmp_path.glob("ai-music-song-*"))


def test_midi_uses_the_melody_it_is_given_and_explains_a_wrong_file(monkeypatch):
    import main
    monkeypatch.setattr(main.MusicEngine, "save_to_history", lambda *a: None)
    client = TestClient(main.app)
    melody = [{"pitch": 60, "start": 0, "length": 4}, {"pitch": 61, "start": 4, "length": 2}]
    res = client.post("/api/generate", json={"melody": melody, "bpm": 120, "structure": "hook"})
    lead, bass = pretty_midi.PrettyMIDI(io.BytesIO(res.content)).instruments
    assert [(n.pitch, round(n.start, 2), round(n.end, 2)) for n in lead.notes] == [(60, 0, 0.5), (62, 0.5, 0.75)]
    assert len(bass.notes) == 16

    res = client.post("/api/remix", files={"file": ("a.mp3", b"ID3")})
    assert res.status_code == 400 and "Song Maker" in res.json()["detail"]


def test_midi_template_sets_the_bass_and_the_chords(monkeypatch):
    import main
    monkeypatch.setattr(main.MusicEngine, "save_to_history", lambda *a: None)
    client = TestClient(main.app)
    res = client.post("/api/generate", json={"bpm": 120, "structure": "hook", "mode": "minor", "root": "A",
                                             "bass": "offbeat", "progression": [0, 5, 2, 6]})
    bass = pretty_midi.PrettyMIDI(io.BytesIO(res.content)).instruments[-1]
    assert [n.pitch for n in bass.notes[::4]] == [45, 53, 48, 55]       # A, F, C, G
    assert [round(n.start, 2) for n in bass.notes[:4]] == [0.25, 0.75, 1.25, 1.75]
    assert client.post("/api/generate", json={"bass": "nope"}).status_code == 422
    assert client.post("/api/generate", json={"progression": [9]}).status_code == 422


FAKE_PROGRAM = """
import sys, uvicorn
sys.path.insert(0, {tests!r})
from fake_ace import make_app
assert sys.argv[1:3] == ["--host", "127.0.0.1"]
uvicorn.run(make_app(), host="127.0.0.1", port=int(sys.argv[4]), log_level="warning")
"""


@pytest.fixture
def program(start, monkeypatch, tmp_path):
    """The app with an engine it can start: the stand-in, run as a program of its own."""
    client = start(online=False)
    script = tmp_path / "fake.py"
    script.write_text(FAKE_PROGRAM.format(tests=str(Path(__file__).parent)))
    popen = ace_program.subprocess.Popen
    monkeypatch.setattr(ace_program, "LOG", tmp_path / "ace.log")
    monkeypatch.setattr(ace_program.subprocess, "Popen",
                        lambda command, **options: popen([sys.executable, str(script), *command[1:]], **options))
    ace = songs.maker.program
    ace.program, ace.models = script, tmp_path
    here = TestClient(client.app, base_url="http://localhost", client=("127.0.0.1", 5))
    here.ace = ace
    yield here
    ace.stop()


def test_the_app_starts_and_stops_the_engine(program):
    assert program.get("/api/songs/engine").json()["startable"] is True
    res = program.put("/api/songs/engine")
    assert res.status_code == 200 and res.json()["ready"] and res.json()["owned"]
    process = program.ace._process
    assert program.put("/api/songs/engine").status_code == 200 and program.ace._process is process  # not a second one
    assert finish(program, post(program, caption="house"))["status"] == "done"
    assert program.delete("/api/songs/engine").json()["online"] is False
    assert process.poll() is not None


def test_the_engine_stops_when_idle_but_not_during_a_song(program, monkeypatch):
    monkeypatch.setattr(ace_program, "IDLE_SECONDS", 0.4)
    busy = [True]
    monkeypatch.setattr(songs.maker, "busy", lambda: busy[0])
    program.put("/api/songs/engine")
    assert program.delete("/api/songs/engine").status_code == 409
    time.sleep(1)
    assert program.ace.owned
    busy[0] = False
    for _ in range(100):
        if not program.ace.owned:
            return
        time.sleep(0.05)
    raise AssertionError("still running")


def test_an_engine_started_elsewhere_is_left_alone(start):
    client = start()
    here = TestClient(client.app, base_url="http://localhost", client=("127.0.0.1", 5))
    assert here.put("/api/songs/engine").json()["owned"] is False
    assert here.delete("/api/songs/engine").status_code == 409
    assert here.get("/api/songs/engine").json()["online"] is True


@pytest.mark.parametrize("client, host, origin", [
    ("192.168.1.9", "localhost", None),
    ("127.0.0.1", "evil.example", None),
    ("127.0.0.1", "localhost", "https://evil.example"),
    ("127.0.0.1", "localhost", "http://localhost.evil.example"),
])
def test_only_the_local_page_starts_programs(program, client, host, origin):
    outside = TestClient(program.app, base_url=f"http://{host}", client=(client, 5))
    for call in (outside.put, outside.delete):
        assert call("/api/songs/engine", headers={"origin": origin} if origin else {}).status_code == 403
    assert not program.ace.owned


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows job object")
def test_the_engine_ends_with_a_killed_backend(tmp_path):
    code = ("import sys, subprocess, time; sys.path.insert(0, sys.argv[1]); import ace_program as a\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "keep = a._end_with_this_process(p); print(p.pid, flush=True); time.sleep(60)")
    backend = subprocess.Popen([sys.executable, "-c", code, str(Path(ace_program.__file__).parent)],
                               stdout=subprocess.PIPE, text=True)
    child = int(backend.stdout.readline())
    backend.kill()
    backend.wait(10)
    for _ in range(100):
        if str(child) not in subprocess.run(["tasklist", "/FI", f"PID eq {child}"], capture_output=True, text=True).stdout:
            return
        time.sleep(0.05)
    raise AssertionError("the engine outlived the backend")
