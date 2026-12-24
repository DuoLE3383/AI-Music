"""Run from backend/: python -m pytest tests          (these tests need ffmpeg and ffprobe)"""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audio_tools  # noqa: E402
import video_mp3  # noqa: E402

FFMPEG, FFPROBE = video_mp3.find("ffmpeg"), video_mp3.find("ffprobe")
pytestmark = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg is not installed")

PICTURE = ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10"]
SOUND = ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100"]


@pytest.fixture(scope="session")
def make(tmp_path_factory):
    """Makes (once) a small file with ffmpeg and returns its bytes."""
    folder, made = tmp_path_factory.mktemp("videos"), {}

    def video(kind="mp4", *extra, inputs=(*PICTURE, *SOUND), seconds=3):
        key = (kind, extra, inputs, seconds)
        if key not in made:
            path = folder / f"{len(made)}.{kind}"
            subprocess.run([FFMPEG, "-v", "error", *inputs, "-t", str(seconds), *extra, str(path)], check=True)
            made[key] = path.read_bytes()
        return made[key]
    return video


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(video_mp3, "maker", video_mp3.Mp3Maker())
    monkeypatch.setattr(video_mp3.tempfile, "tempdir", str(tmp_path))
    app = FastAPI()
    app.include_router(video_mp3.router)
    return TestClient(app)


def post(client, content, name="video.mp4", **data):
    return client.post("/api/mp3/jobs", data=data, files={"file": (name, content)})


def wait(client, res, seconds=30):
    assert res.status_code == 202, res.text
    end = time.time() + seconds
    while time.time() < end:
        job = client.get(f"/api/mp3/jobs/{res.json()['id']}").json()
        if job["status"] not in audio_tools.ACTIVE:
            return job
        time.sleep(0.02)
    raise AssertionError(f"not finished: {job}")


def look(client, job, tmp_path):
    """What ffprobe says about the finished MP3."""
    path = tmp_path / "answer.mp3"
    path.write_bytes(client.get(f"/api/mp3/jobs/{job['id']}/sound.mp3").content)
    found = json.loads(subprocess.run([FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                                      capture_output=True, check=True).stdout)
    assert [s["codec_name"] for s in found["streams"]] == ["mp3"]      # no picture left
    return found["streams"][0], found["format"]


@pytest.mark.parametrize("kind", ["mp4", "mov", "mkv", "webm", "m4a"])
def test_every_format_gives_an_mp3(client, make, tmp_path, kind):
    inputs = SOUND if kind == "m4a" else (*PICTURE, *SOUND)
    job = wait(client, post(client, make(kind, inputs=tuple(inputs)), f"x.{kind.upper()}"))
    assert (job["status"], job["progress"], job["tracks"], job["note"]) == ("done", 1.0, ["sound"], None)
    stream, info = look(client, job, tmp_path)
    assert abs(float(info["duration"]) - 3) < 0.15
    assert abs(int(stream["bit_rate"]) - 192000) < 2000        # the default


@pytest.mark.parametrize("kbps", [128, 192, 320])
@pytest.mark.parametrize("sound", ["sample_rate=48000", "sample_rate=22050"])
def test_the_chosen_quality_is_used(client, make, tmp_path, kbps, sound):
    source = make(inputs=(*PICTURE, "-f", "lavfi", "-i", f"sine={sound}"))
    stream, _ = look(client, wait(client, post(client, source, kbps=kbps)), tmp_path)
    assert abs(int(stream["bit_rate"]) - kbps * 1000) < 2000


def test_surround_sound_becomes_stereo(client, make, tmp_path):
    source = make("mkv", "-ac", "6", "-c:a", "ac3")
    stream, _ = look(client, wait(client, post(client, source, "a.mkv")), tmp_path)
    assert stream["channels"] == 2


@pytest.mark.parametrize("name,coded", [
    ("Bài hát của tôi.mp4", "B%C3%A0i%20h%C3%A1t%20c%E1%BB%A7a%20t%C3%B4i.mp3"),
    ("我的歌.mp4", "%E6%88%91%E7%9A%84%E6%AD%8C.mp3"),
])
def test_the_download_keeps_the_name(client, make, name, coded):
    job = wait(client, post(client, make(), name))
    assert job["name"] == Path(name).stem
    track = client.get(f"/api/mp3/jobs/{job['id']}/sound.mp3")
    assert track.headers["content-type"] == "audio/mpeg"
    assert coded in track.headers["content-disposition"]


def test_a_name_is_never_used_as_a_path_or_an_option(client, make, tmp_path):
    for name in ("../../evil.mp4", "-y & calc.mp4", "http://example.com/a.mp4"):
        assert wait(client, post(client, make(), name))["status"] == "done"
    assert all(p.name.startswith("ai-music-mp3-") for p in tmp_path.iterdir())


def test_the_place_of_recording_is_not_kept(client, make, tmp_path):
    source = make("mp4", "-metadata", "location=+21.0285+105.8542/", "-metadata", "title=Private")
    _, info = look(client, wait(client, post(client, source)), tmp_path)
    assert not {"location", "title"} & {k.lower() for k in info.get("tags", {})}


PLAYLIST = b"#EXTM3U\n#EXT-X-TARGETDURATION:3\n#EXTINF:3,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n"


@pytest.mark.parametrize("name,content,data,why", [
    ("a.txt", b"hello", {}, "Use an MP4"),
    ("a.avi", b"hello", {}, "Use an MP4"),
    ("a", b"hello", {}, "Use an MP4"),
    ("a.mp4", b"this is not a video", {}, "cannot be read"),
    ("a.mp4", b"", {}, "cannot be read"),
    ("a.mp4", PLAYLIST, {}, "cannot be read"),
    ("a.mp4", b"ffconcat version 1.0\nfile 'C:/Windows/win.ini'\n", {}, "Use an MP4"),
    ("a.mp4", b"x", {"kbps": 64}, "128, 192 or 320"),
])
def test_bad_requests_are_refused_and_leave_no_files(client, tmp_path, name, content, data, why):
    res = post(client, content, name, **data)
    assert res.status_code == 400 and why in res.json()["detail"], res.text
    assert not list(tmp_path.glob("ai-music-*"))


def test_another_format_with_the_wrong_ending(client, make):
    res = post(client, make("avi"), "a.mp4")
    assert (res.status_code, res.json()["detail"]) == (400, video_mp3.WRONG_TYPE)


def test_a_video_without_sound(client, make, tmp_path):
    res = post(client, make(inputs=tuple(PICTURE)))
    assert (res.status_code, res.json()["detail"]) == (400, video_mp3.NO_SOUND)
    assert not list(tmp_path.glob("ai-music-*"))


def test_a_cut_off_file(client, make):
    normal = make()         # its index is at the end, so half of it is useless
    res = post(client, normal[:len(normal) // 2])
    assert (res.status_code, res.json()["detail"]) == (400, video_mp3.BROKEN)
    early = make("mp4", "-movflags", "+faststart", seconds=20)      # index first: half of it still plays
    job = wait(client, post(client, early[:len(early) // 2]))
    assert job["status"] == "done" and "damaged" in job["note"]


def test_limits(client, make, tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(video_mp3, "MAX_BYTES", 1000)
        res = post(client, make())
        assert res.status_code == 413 and "over" in res.json()["detail"]
    monkeypatch.setattr(video_mp3, "MAX_MINUTES", 0.01)
    res = post(client, make())
    assert res.status_code == 400 and "at most" in res.json()["detail"]
    assert not list(tmp_path.glob("ai-music-*"))


def test_a_long_file_that_does_not_say_its_length(client, make, monkeypatch):
    source = make("webm", "-live", "1", seconds=20)
    job = wait(client, post(client, source, "a.webm"))
    assert job["status"] == "done"
    monkeypatch.setattr(video_mp3, "MAX_MINUTES", 0.01)
    job = wait(client, post(client, source, "a.webm"))
    assert job["status"] == "failed" and "at most" in job["error"]


def test_no_ffmpeg(client, make, tmp_path, monkeypatch):
    source = make()
    monkeypatch.setattr(video_mp3, "find", lambda program: None)
    res = post(client, source)
    assert (res.status_code, res.json()["detail"]) == (503, video_mp3.MISSING)
    assert not list(tmp_path.glob("ai-music-*"))


@pytest.fixture
def slow(monkeypatch):
    """ffmpeg reads the file at playing speed, so that a job can be caught while it runs."""
    monkeypatch.setattr(video_mp3, "SAFE", [*video_mp3.SAFE, "-re"])
    monkeypatch.setattr(video_mp3, "probe", lambda source: (20, 44100))


def test_cancel_stops_ffmpeg_and_removes_the_files(client, make, tmp_path, slow):
    job_id = post(client, make(seconds=20)).json()["id"]
    end = time.time() + 10
    while not client.get(f"/api/mp3/jobs/{job_id}").json()["progress"] and time.time() < end:
        time.sleep(0.05)
    assert client.delete(f"/api/mp3/jobs/{job_id}").status_code == 200
    assert client.get(f"/api/mp3/jobs/{job_id}").status_code == 404
    end = time.time() + 5       # far less than the 20 seconds the job would take
    while list(tmp_path.glob("ai-music-*")) and time.time() < end:
        time.sleep(0.05)
    assert not list(tmp_path.glob("ai-music-*"))


def test_a_job_that_takes_too_long_is_stopped(client, make, monkeypatch, slow):
    monkeypatch.setattr(video_mp3, "CONVERT_SECONDS", 1)
    job = wait(client, post(client, make(seconds=20)), 10)
    assert job["status"] == "failed" and "more than" in job["error"]


def test_the_video_is_removed_when_the_mp3_is_ready(client, make, tmp_path):
    wait(client, post(client, make()))
    assert [p.name for p in tmp_path.glob("ai-music-mp3-*/*")] == ["sound.mp3"]
