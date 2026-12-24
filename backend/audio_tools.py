"""Audio Studio: HarmoChrono's music splitter, voice clean and voice lock as background jobs.

A song takes minutes on a CPU, so a request only queues the work. The client then polls the job
and downloads the finished WAV files.
"""
import logging
import shutil
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import soundfile as sf
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

import audio_gpu
from harmochrono import MusicSeparator, VoiceIsolator, VoiceLock

log = logging.getLogger(__name__)

# tool -> quality -> (class, preset)
MODELS = {
    "separate": {"base": (MusicSeparator, "sep_base_48k"), "pro": (MusicSeparator, "sep_pro_48k")},
    "clean": {"base": (VoiceIsolator, "se_base_48k"), "pro": (VoiceIsolator, "se_pro_48k")},
    "lock": {"base": (VoiceLock, "tse_16k")},
}
# the exact model files this app was tested with: a later change on Hugging Face is not picked up by itself
WEIGHTS = "7e4eb9ac9a3d1306b8dbe00a8eda789929dd2e9b"
MAX_BYTES = 200 * 1024 * 1024
MAX_MINUTES = 15
KEEP_JOBS = 10      # older finished jobs and their files are removed
MAX_ACTIVE = 5      # waiting or running, so uploads cannot fill the disk
ACTIVE = ("queued", "running")


class Cancelled(Exception):
    pass


@dataclass
class Job:
    tool: str
    quality: str
    mode: str
    name: str       # the upload's name without its extension, for downloads
    folder: Path
    source: Path
    reference: Path | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "queued"
    progress: float = 0.0
    error: str | None = None
    outputs: dict = field(default_factory=dict)     # track name -> file
    cancelled: bool = False
    waiting: bool = False       # running, but another job is using the graphics card

    def view(self) -> dict:
        return {"id": self.id, "tool": self.tool, "name": self.name, "status": self.status,
                "progress": round(self.progress, 3), "error": self.error, "tracks": list(self.outputs),
                "waiting_for_card": self.waiting}


class AudioStudio:
    """Runs one job at a time: a model holds the state of a single stream and uses several cores."""

    def __init__(self, load=lambda cls, preset: cls.from_pretrained(preset, revision=WEIGHTS)):
        self._load = load
        self._models = {}
        self._jobs = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="audio-studio")

    def submit(self, job: Job) -> None:
        with self._lock:
            if sum(j.status in ACTIVE for j in self._jobs.values()) >= MAX_ACTIVE:
                raise HTTPException(status_code=429, detail="Too many files are waiting. Try again when one is done.")
            self._jobs[job.id] = job
            finished = [j for j in self._jobs.values() if j.status not in ACTIVE]
            stale = finished[:max(0, len(self._jobs) - KEEP_JOBS)]
            for old in stale:
                del self._jobs[old.id]
        for old in stale:
            shutil.rmtree(old.folder, ignore_errors=True)
        self._pool.submit(self._run, job)

    def get(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    def cancel(self, job_id: str) -> None:
        """Stop the job if it is still active, and delete its files."""
        job = self.get(job_id)
        with self._lock:
            job.cancelled = True
            running = job.status == "running"
            self._jobs.pop(job_id, None)
        if not running:     # a running job's files are removed by the worker, which may be writing them
            shutil.rmtree(job.folder, ignore_errors=True)

    def _model(self, job: Job):
        cls, preset = MODELS[job.tool][job.quality]
        if preset not in self._models:
            self._models[preset] = self._load(cls, preset)
        return self._models[preset]

    def _on_card(self, job: Job) -> dict | None:
        """The outputs from the graphics card, or None if this job should run on the CPU."""
        # Song Maker's jobs come through here too, and have no model of ours
        cls, preset = MODELS.get(job.tool, {}).get(job.quality, (None, None))
        if not audio_gpu.wanted(preset):
            return None
        if not audio_gpu.installed():       # known without a turn, so do not wait for one
            log.warning("AUDIO_STUDIO_GPU is set but requirements-gpu.txt is not installed: using the CPU")
            return None
        try:
            with audio_gpu.card.turn(job, Cancelled):
                # not kept between jobs: the card's memory is also needed to make songs
                return self._process(job, self._load(audio_gpu.on_card(cls), preset))
        except Cancelled:
            raise
        except Exception:
            log.warning("The graphics card could not run Audio Studio job %s: using the CPU", job.id, exc_info=True)
            job.progress = 0.0
            return None

    def _run(self, job: Job) -> None:
        try:
            with self._lock:
                if job.cancelled:
                    raise Cancelled
                job.status = "running"
            outputs = self._on_card(job) or self._process(job, self._model(job))
            with self._lock:
                if job.cancelled:
                    raise Cancelled
                job.outputs, job.progress, job.status = outputs, 1.0, "done"
        except Cancelled:
            job.status = "cancelled"
            shutil.rmtree(job.folder, ignore_errors=True)
        except Exception as e:
            log.exception("Audio Studio job %s failed", job.id)
            job.error, job.status = str(e) or type(e).__name__, "failed"
            if job.cancelled:
                shutil.rmtree(job.folder, ignore_errors=True)

    @staticmethod
    def _process(job: Job, model) -> dict:
        info = sf.info(str(job.source))
        total = max(1, info.duration * model.sample_rate / (model.hop_samples * model.block_frames))
        step, done = model._step, 0

        def counted(samples):
            """Every model works through the file in small steps: count them, and stop here if asked."""
            nonlocal done
            if job.cancelled:
                raise Cancelled
            done += 1
            job.progress = min(0.99, done / total)
            return step(samples)

        model._step = counted
        try:
            if job.tool == "separate":
                out = {"vocals": job.folder / "vocals.wav", "backing": job.folder / "backing.wav"}
                model.process_file(job.source, out["vocals"], out["backing"])
                return out
            out = {"voice": job.folder / "voice.wav"}
            if job.tool == "lock":
                model.set_mode(job.mode)
                model.enroll(job.reference)
            model.process_file_streaming(job.source, out["voice"])
            return out
        finally:
            del model._step     # back to the class's own method
            if job.tool == "lock":
                model.clear_enrollment()    # do not keep a person's voice print


studio = AudioStudio()
router = APIRouter(prefix="/api/audio", tags=["Audio Studio"])


def _save(upload: UploadFile, path: Path) -> None:
    size = 0
    with path.open("wb") as f:
        while chunk := upload.file.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise HTTPException(status_code=413, detail=f"The file is over {MAX_BYTES >> 20} MB")
            f.write(chunk)


def _seconds(path: Path, what: str) -> float:
    try:
        return sf.info(str(path)).duration
    except sf.LibsndfileError:
        raise HTTPException(status_code=400, detail=f"{what} is not audio this app can read. "
                                                    "Use WAV, FLAC, MP3 or OGG.") from None


@router.post("/jobs", status_code=202)
def create_job(
    file: UploadFile = File(...),
    tool: str = Form("separate"),
    quality: str = Form("base"),
    mode: str = Form("keep"),
    reference: UploadFile | None = File(None),
):
    if quality not in MODELS.get(tool, {}):
        raise HTTPException(status_code=400, detail="Unknown tool or quality")
    if mode not in ("keep", "mute"):
        raise HTTPException(status_code=400, detail="Mode must be keep or mute")
    if tool == "lock" and reference is None:
        raise HTTPException(status_code=400, detail="Voice Lock needs a short sample of the speaker")

    folder = Path(tempfile.mkdtemp(prefix="ai-music-"))
    try:
        # libsndfile recognises the format by content, so the upload's own name is never used on disk
        source, sample = folder / "source", None
        _save(file, source)
        seconds = _seconds(source, "The file")
        if seconds <= 0:
            raise HTTPException(status_code=400, detail="The file has no audio in it")
        if seconds > MAX_MINUTES * 60:
            raise HTTPException(status_code=400, detail=f"Use a file of at most {MAX_MINUTES} minutes")
        if tool == "lock":
            sample = folder / "reference"
            _save(reference, sample)
            if not 0.25 <= _seconds(sample, "The speaker sample") <= 30:
                raise HTTPException(status_code=400, detail="Use a speaker sample of 0.25 to 30 seconds")
        job = Job(tool, quality, mode, Path(file.filename or "audio").stem, folder, source, sample)
        studio.submit(job)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return job.view()


@router.get("/jobs/{job_id}")
def read_job(job_id: str):
    return studio.get(job_id).view()


@router.get("/jobs/{job_id}/{track}.wav")
def read_track(job_id: str, track: str):
    job = studio.get(job_id)
    if track not in job.outputs:
        raise HTTPException(status_code=404, detail="Track not found")
    return FileResponse(job.outputs[track], media_type="audio/wav", filename=f"{job.name} - {track}.wav")


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str):
    studio.cancel(job_id)
    return {"status": "deleted"}
