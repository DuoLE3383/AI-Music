"""Song Maker: create, remix, repair, extend and analyse songs with ACE-Step 1.5.

The model runs in its own program, acestep.cpp's ace-server, which this app only talks to over HTTP.
"""
import json
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import soundfile as sf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

import audio_gpu
from ace_program import LOG, AceProgram, StartError
from audio_tools import ACTIVE, AudioStudio, Cancelled, Job, _save, _seconds

log = logging.getLogger(__name__)

ENGINE_URL = os.environ.get("ACE_STEP_URL", "http://127.0.0.1:3941").rstrip("/")
MAX_SECONDS = 600       # the model's own limit
INSTRUMENTAL = "[Instrumental]"
OFFLINE = "ACE-Step is not running. Start it in Song Maker, then try again."
LOCAL = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"    # pages allowed to use this API
POLL_SECONDS = 1.0
MAX_MISSES = 10         # polls in a row without an answer before giving up


class SongRequest(BaseModel):
    task: str = Field("create", pattern="^(create|remix|repair|extend|analyse)$")
    caption: str = Field("", max_length=2000)
    lyrics: str = Field("", max_length=8000)
    instrumental: bool = True
    bpm: int = Field(0, ge=0, le=300)                   # 0: the model chooses
    key: str = Field("", pattern="^([A-G][#b]? (major|minor))?$")
    duration: float = Field(60, ge=10, le=MAX_SECONDS)
    variations: int = Field(1, ge=1, le=4)
    seed: int = Field(-1, ge=-1, le=2**31 - 1)
    strength: float = Field(0.5, ge=0, le=1)            # remix: how much of the source is heard
    start: float = Field(0, ge=0)                       # repair: the part to make again, in seconds
    end: float = Field(0, ge=0)
    extra: float = Field(30, ge=5, le=240)              # extend: seconds to add


@dataclass
class SongJob(Job):
    request: SongRequest = field(default_factory=SongRequest)
    seconds: float = 0.0        # length of the source
    info: dict | None = None    # what the model says about the song

    def view(self) -> dict:
        return {**super().view(), "info": self.info}


class EngineError(Exception):
    pass


class Engine:
    """The few calls of ace-server this app needs. Its work endpoints return a job id to poll."""

    def __init__(self, url=ENGINE_URL, transport=None):
        self.url = url
        # trust_env off: a system proxy must not get requests meant for this computer
        self._http = httpx.Client(base_url=url, timeout=httpx.Timeout(300, connect=3),
                                  trust_env=False, transport=transport)

    def models(self) -> dict:
        """Model names by kind. Raises httpx.HTTPError when the engine is not there."""
        res = self._http.get("/props", timeout=5)
        res.raise_for_status()
        return res.json()["models"]

    def run(self, path: str, cancelled, **body) -> httpx.Response:
        res = self._http.post(path, **body)
        if res.is_error:
            raise EngineError(f"ACE-Step refused the request: {self._reason(res)}")
        job, misses = {"id": res.json()["id"]}, 0
        while True:
            if cancelled():
                try:
                    self._http.post("/job", params={**job, "cancel": 1}, timeout=5)
                except httpx.HTTPError:
                    log.warning("Could not tell ACE-Step to stop job %s", job["id"])
                raise Cancelled
            try:
                answer = self._http.get("/job", params=job, timeout=10)
                misses = 0
            except httpx.TransportError:
                misses += 1
                if misses >= MAX_MISSES:
                    raise
                time.sleep(POLL_SECONDS)
                continue
            if answer.is_error:
                raise EngineError(f"ACE-Step lost the job: {self._reason(answer)}")
            status = answer.json()["status"]
            if status == "done":
                result = self._http.get("/job", params={**job, "result": 1})
                if result.is_error:
                    raise EngineError(f"ACE-Step lost the result: {self._reason(result)}")
                return result
            if status != "running":
                raise EngineError(f"ACE-Step could not finish. The ace-server window or {LOG} shows why; "
                                  "a common cause is too little graphics memory.")
            time.sleep(POLL_SECONDS)

    @staticmethod
    def _reason(res: httpx.Response) -> str:
        try:
            return str(res.json()["error"])
        except (ValueError, KeyError, TypeError):
            return f"error {res.status_code}"


def split_parts(res: httpx.Response) -> list[tuple[str, bytes]]:
    """The (content type, body) parts of a multipart/mixed answer."""
    found = re.search(r'boundary="?([^";]+)', res.headers.get("content-type", ""))
    if not found:
        raise EngineError("ACE-Step sent an answer this app cannot read")
    parts = []
    for chunk in (b"\r\n" + res.content).split(b"\r\n--" + found[1].encode())[1:]:
        head, gap, body = chunk.partition(b"\r\n\r\n")
        if gap:
            kind = re.search(rb"content-type:\s*([^\r\n;]+)", head, re.I)
            parts.append((kind[1].decode().strip().lower() if kind else "", body))
    return parts


def engine_request(job: SongJob, dit: str) -> dict:
    """What the user asked for, in ace-server's words."""
    r = job.request
    out = {"caption": r.caption, "lyrics": INSTRUMENTAL if r.instrumental else r.lyrics, "synth_model": dit,
           "seed": r.seed, "synth_batch_size": r.variations, "output_format": "wav24"}
    if r.bpm:
        out["bpm"] = r.bpm
    if r.key:
        out["keyscale"] = r.key
    if r.task == "create":
        out |= {"task_type": "text2music", "duration": r.duration, "timesignature": "4"}
    elif r.task == "remix":
        out |= {"task_type": "cover-nofsq", "audio_cover_strength": r.strength}
    elif r.task == "repair":
        out |= {"task_type": "repaint", "repainting_start": r.start, "repainting_end": r.end}
    elif r.task == "extend":
        out |= {"task_type": "repaint", "repainting_start": job.seconds, "repainting_end": job.seconds + r.extra}
    return out


class SongMaker(AudioStudio):
    """The same queue as Audio Studio, with the work done by ACE-Step."""

    def __init__(self, engine: Engine | None = None):
        super().__init__()
        self.engine = engine or Engine()
        self.program = AceProgram(str(self.engine.url))

    def busy(self) -> bool:
        return any(j.status in ACTIVE for j in list(self._jobs.values()))

    def _model(self, job):
        return self.engine

    def _process(self, job: SongJob, engine: Engine) -> dict:
        with audio_gpu.card.turn(job, Cancelled):
            return self._make(job, engine)

    def _make(self, job: SongJob, engine: Engine) -> dict:
        def cancelled():
            return job.cancelled

        try:
            models = engine.models()
            dit = next((m for m in models["dit"] if "turbo" in m.lower()), next(iter(models["dit"]), ""))
            if job.request.task == "analyse":
                with job.source.open("rb") as audio:
                    parts = split_parts(engine.run("/understand", cancelled, files={"audio": ("source.wav", audio)}))
                job.info = self._info(next(body for kind, body in parts if kind == "application/json"))
                return {}

            request = engine_request(job, dit)
            if job.request.task == "create" and models["lm"]:
                # the language model writes what is missing (lyrics, key, tempo) and plans the song
                planned = engine.run("/lm", cancelled, json=request).json()[0]
                request = {**planned, **{k: request[k] for k in ("synth_model", "synth_batch_size", "output_format")}}
                job.info = self._info(json.dumps(planned))

            body = {"request": (None, json.dumps(request), "application/json")}
            if job.request.task == "create":
                parts = split_parts(engine.run("/synth", cancelled, files=body))
            else:
                with job.source.open("rb") as audio:
                    body["audio"] = ("source.wav", audio)
                    if job.request.task == "remix":     # the source is also the example of the sound
                        body["ref_audio"] = ("source.wav", job.source.read_bytes())
                    parts = split_parts(engine.run("/synth", cancelled, files=body))
        except httpx.ConnectError:
            raise EngineError(OFFLINE) from None
        except httpx.HTTPError as e:
            raise EngineError(f"The connection to ACE-Step was lost ({type(e).__name__})") from None

        songs = [body for kind, body in parts if kind.startswith("audio/")]
        if not songs:
            raise EngineError("ACE-Step sent back no audio")
        outputs = {}
        for n, song in enumerate(songs, 1):
            outputs[f"version-{n}"] = path = job.folder / f"version-{n}.wav"
            path.write_bytes(song)
        return outputs

    @staticmethod
    def _info(text) -> dict:
        found = json.loads(text)
        found = found[0] if isinstance(found, list) else found
        return {name: found[key] for name, key in (("bpm", "bpm"), ("key", "keyscale"), ("time", "timesignature"),
                ("language", "vocal_language"), ("caption", "caption"), ("lyrics", "lyrics")) if found.get(key)}


maker = SongMaker()
router = APIRouter(prefix="/api/songs", tags=["Song Maker"])


@router.get("/engine")
def read_engine():
    """Whether ACE-Step answers, and what the models it has can do."""
    control = {"startable": maker.program.installed, "owned": maker.program.owned}
    try:
        models = maker.engine.models()
    except (httpx.HTTPError, ValueError, KeyError):
        return {"online": False, "ready": False, "writer": False, "models": {}, **control}
    return {**control, "online": True, "ready": all(models.get(k) for k in ("dit", "embedding", "vae")),
            "writer": bool(models.get("lm")), "models": models}


def _local(request: Request) -> None:
    """Only this computer, and only this app's page, may start or stop programs."""
    here = request.client and request.client.host in ("127.0.0.1", "::1")
    origin = request.headers.get("origin")
    if not here or request.url.hostname not in ("localhost", "127.0.0.1") \
            or (origin is not None and not re.fullmatch(LOCAL, origin)):
        raise HTTPException(status_code=403, detail="Only the app on this computer can do that")


@router.put("/engine", dependencies=[Depends(_local)])
def start_engine():
    try:
        maker.program.start(lambda: read_engine()["online"], maker.busy)
    except (StartError, OSError) as e:
        raise HTTPException(status_code=503, detail=str(e)) from None
    return read_engine()


@router.delete("/engine", dependencies=[Depends(_local)])
def stop_engine():
    if not maker.program.owned:
        raise HTTPException(status_code=409, detail="This app did not start ACE-Step, so it does not stop it")
    if maker.busy():
        raise HTTPException(status_code=409, detail="A song is being made. Wait for it, or cancel it first.")
    maker.program.stop()
    return read_engine()


def _check(r: SongRequest, engine: dict) -> None:
    if not engine["online"]:
        raise HTTPException(status_code=503, detail=OFFLINE)
    if not engine["ready"]:
        raise HTTPException(status_code=503, detail="ACE-Step is running but a model file is missing. "
                                                    "It needs a DiT, a text encoder and a VAE (see the README).")
    if r.task == "analyse":
        if not engine["writer"]:
            raise HTTPException(status_code=400, detail="Analysing needs ACE-Step's language model (acestep-5Hz-lm)")
        return
    if not r.caption.strip():
        raise HTTPException(status_code=400, detail="Describe the sound you want")
    if not r.instrumental and not r.lyrics.strip() and not (r.task == "create" and engine["writer"]):
        raise HTTPException(status_code=400, detail="Write the lyrics, or choose instrumental")


@router.post("/jobs", status_code=202)
def create_job(request: str = Form(...), file: UploadFile | None = File(None)):
    try:
        r = SongRequest.model_validate_json(request)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "request"
        raise HTTPException(status_code=400, detail=f"{where}: {first['msg']}") from None
    if r.task != "create" and file is None:
        raise HTTPException(status_code=400, detail="Choose a song first")
    maker.program.used = time.monotonic()
    _check(r, read_engine())

    folder = Path(tempfile.mkdtemp(prefix="ai-music-song-"))
    try:
        source, seconds, name = folder / "source.wav", 0.0, "song"
        if r.task != "create":
            upload = folder / "upload"
            _save(file, upload)
            seconds, name = _seconds(upload, "The file"), Path(file.filename or "song").stem
            if not 1 <= seconds <= MAX_SECONDS:
                raise HTTPException(status_code=400, detail=f"Use a song of 1 second to {MAX_SECONDS // 60} minutes")
            if r.task == "extend" and seconds + r.extra > MAX_SECONDS:
                raise HTTPException(status_code=400, detail=f"The longer song would be over {MAX_SECONDS // 60} minutes")
            if r.task == "repair" and not r.start < r.end <= seconds + 0.5:
                raise HTTPException(status_code=400, detail="Choose a start and an end inside the song")
            # ace-server reads WAV and MP3 only: give it the same thing whatever was uploaded
            with sf.SoundFile(str(upload)) as src, \
                    sf.SoundFile(str(source), "w", src.samplerate, src.channels, "PCM_16", format="WAV") as dst:
                for block in src.blocks(1 << 16, dtype="float32"):
                    dst.write(block)
            upload.unlink()
        job = SongJob(r.task, "", "", name, folder, source, request=r, seconds=seconds)
        maker.submit(job)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return job.view()


@router.get("/jobs/{job_id}")
def read_job(job_id: str):
    return maker.get(job_id).view()


@router.get("/jobs/{job_id}/{track}.wav")
def read_track(job_id: str, track: str):
    job = maker.get(job_id)
    if track not in job.outputs:
        raise HTTPException(status_code=404, detail="Track not found")
    return FileResponse(job.outputs[track], media_type="audio/wav", filename=f"{job.name} - {job.tool} {track}.wav")


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str):
    maker.cancel(job_id)
    return {"status": "deleted"}
