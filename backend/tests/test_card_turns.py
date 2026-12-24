"""Audio Studio and Song Maker take turns on the graphics card. No card and no model: both are stand-ins."""
import time

import pytest

import audio_gpu
import audio_tools
from test_audio_tools import FakeModel, loads, tone
from test_songs import start  # noqa: F401  (a fixture)


def until(what, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        found = what()
        if found:
            return found
        time.sleep(0.01)
    raise AssertionError("did not happen")


@pytest.fixture
def app(start, monkeypatch):  # noqa: F811
    """Both tools in one app. `app.model` is the studio's model on the card, stopped at its first step."""
    def go(**engine):
        client = start(**engine)
        client.model = FakeModel()
        client.model.gate.clear()
        client.seen = loads(monkeypatch, client.model)
        monkeypatch.setenv("AUDIO_STUDIO_GPU", "1")
        client.app.include_router(audio_tools.router)
        return client
    return go


def song(app):
    return "songs", app.post("/api/songs/jobs", data={"request": '{"caption": "house", "duration": 10}'}).json()["id"]


def split(app, **data):
    return "audio", app.post("/api/audio/jobs", data=data, files={"file": ("a.wav", tone())}).json()["id"]


def read(app, job):
    return app.get("/api/{}/jobs/{}".format(*job)).json()


def ends(app, job, status="done"):
    found = until(lambda: (j := read(app, job))["status"] not in audio_tools.ACTIVE and j)
    assert found["status"] == status and found["waiting_for_card"] is False
    return found


def test_a_song_waits_for_audio_studio(app):
    app = app()
    first = split(app)
    assert app.model.started.wait(5)
    second = song(app)
    until(lambda: read(app, second)["waiting_for_card"])
    assert not app.engine.calls and not read(app, first)["waiting_for_card"]
    app.model.gate.set()
    ends(app, first)
    ends(app, second)
    assert app.engine.calls


def test_audio_studio_waits_for_a_song_but_not_on_the_cpu(app):
    app = app(seconds=1.5)
    app.model.gate.set()
    first = song(app)
    until(lambda: app.engine.calls)
    on_cpu = split(app, tool="clean")       # base quality has no version for the card
    ends(app, on_cpu)
    assert read(app, first)["status"] == "running"
    second = split(app)
    until(lambda: read(app, second)["waiting_for_card"])
    assert app.seen == ["VoiceIsolator"]
    ends(app, first)
    ends(app, second)
    assert app.seen == ["VoiceIsolator", "GpuMusicSeparator"]


def test_cancel_while_waiting_leaves_the_line_and_the_other_job_alone(app, tmp_path):
    app = app()
    first = split(app)
    assert app.model.started.wait(5)
    second = song(app)
    until(lambda: read(app, second)["waiting_for_card"])
    assert app.delete("/api/songs/jobs/" + second[1]).status_code == 200
    until(lambda: len(audio_gpu.card._line) == 1)
    until(lambda: not list(tmp_path.glob("ai-music-song-*")))
    assert read(app, first)["status"] == "running" and not app.engine.calls
    app.model.gate.set()
    ends(app, first)
    ends(app, song(app))


def test_cancelling_a_song_gives_the_card_back(app):
    app = app(seconds=30)
    app.model.gate.set()
    first = song(app)
    until(lambda: app.engine.jobs)
    second = split(app)
    until(lambda: read(app, second)["waiting_for_card"])
    app.delete("/api/songs/jobs/" + first[1])
    ends(app, second)


def test_a_failed_song_gives_the_card_back(app):
    app = app(fail=True)
    app.model.gate.set()
    ends(app, song(app), "failed")
    ends(app, split(app))
    assert app.seen == ["GpuMusicSeparator"]


def test_an_error_on_the_card_gives_it_back_before_the_cpu_takes_over(app, monkeypatch):
    app = app()
    slow = FakeModel()
    slow.gate.clear()

    def load(cls, preset):
        if issubclass(cls, audio_gpu._OnCard):
            raise RuntimeError("device removed")
        return slow
    monkeypatch.setattr(audio_tools.studio, "_load", load)
    first = split(app)
    assert slow.started.wait(5)
    ends(app, song(app))        # while the first is still busy on the CPU
    assert read(app, first)["status"] == "running"
    slow.gate.set()
    ends(app, first)
