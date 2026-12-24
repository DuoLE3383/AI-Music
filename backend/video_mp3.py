"""Audio Studio's MP4 to MP3: takes the sound out of a video with ffmpeg, on this computer."""
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from audio_tools import AudioStudio, Cancelled, Job

log = logging.getLogger(__name__)

TYPES = (".mp4", ".mov", ".mkv", ".webm", ".m4a")
KBPS = (128, 192, 320)
RATES = (32000, 44100, 48000)       # the sample rates at which MP3 has all of these bitrates
MAX_BYTES = 1024 * 1024 * 1024      # larger than for audio: 15 minutes of video can be this big
MAX_MINUTES = 15                    # as in the other tools, so the result can be opened in them
PROBE_SECONDS = 30
CONVERT_SECONDS = 600
WRONG_TYPE = "Use an MP4, MOV, MKV, WEBM or M4A file."
BROKEN = "This file cannot be read. It is broken, or not really a video."
NO_SOUND = "This video has no sound track."
TOO_LONG = "Use a video of at most {} minutes"
MISSING = "ffmpeg is not installed on this computer. Install it, restart the backend, then try again (see the README)."
# Only plain files in these formats: a playlist or a link inside an upload must not reach the network or other files
SAFE = ["-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"]
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)     # no console window on Windows


class ConvertError(Exception):
    pass


@dataclass
class Mp3Job(Job):
    kbps: int = 192
    rate: int = 48000
    seconds: float = 0.0        # 0: the file does not say
    note: str | None = None

    def view(self) -> dict:
        return {**super().view(), "note": self.note}


def find(program: str) -> str | None:
    """ffmpeg or ffprobe: from PATH, or where winget puts it (PATH may be older than the installation)."""
    winget = Path(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links")
    return shutil.which(program) or shutil.which(program, path=str(winget))


def probe(source: Path) -> tuple[float, int]:
    """The length in seconds and the sample rate of the first sound track. Raises HTTPException when unusable."""
    program = find("ffprobe")
    if not program or not find("ffmpeg"):
        raise HTTPException(status_code=503, detail=MISSING)
    try:
        res = subprocess.run([program, "-v", "error", *SAFE, "-show_entries", "format=duration:stream=codec_type,sample_rate",
                              "-of", "json", "-i", str(source)], stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=PROBE_SECONDS, creationflags=HIDDEN)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=400, detail=BROKEN) from None
    if res.returncode:
        raise HTTPException(status_code=400, detail=WRONG_TYPE if b"whitelist" in res.stderr else BROKEN)
    found = json.loads(res.stdout)
    sound = next((s for s in found.get("streams", []) if s.get("codec_type") == "audio"), None)
    if sound is None:
        raise HTTPException(status_code=400, detail=NO_SOUND)
    return float(found.get("format", {}).get("duration") or 0), int(sound.get("sample_rate") or 0)


class Mp3Maker(AudioStudio):
    """The same queue as Audio Studio, with the work done by ffmpeg."""

    def _model(self, job):
        return find("ffmpeg")

    def _process(self, job: Mp3Job, ffmpeg: str | None) -> dict:
        try:
            if not ffmpeg:
                raise ConvertError(MISSING)
            return {"sound": self._convert(job, ffmpeg)}
        finally:
            job.source.unlink(missing_ok=True)      # videos are big, and only the MP3 is needed from here on

    @staticmethod
    def _convert(job: Mp3Job, ffmpeg: str) -> Path:
        out, report = job.folder / "sound.mp3", job.folder / "ffmpeg.log"
        # the video's own tags are left out: a phone writes the place of recording in them
        command = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-nostats", "-progress", "pipe:1", *SAFE,
                   "-i", str(job.source), "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                   "-map_chapters", "-1", "-c:a", "libmp3lame", "-b:a", f"{job.kbps}k", "-ar", str(job.rate),
                   "-f", "mp3", str(out)]
        done, late, long = 0.0, threading.Event(), False
        with report.open("wb") as errors:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                                       text=True, creationflags=HIDDEN)

            def stop():
                late.set()
                process.kill()

            timer = threading.Timer(CONVERT_SECONDS, stop)
            timer.start()
            try:
                for line in process.stdout:     # ffmpeg reports about twice a second
                    if job.cancelled:
                        raise Cancelled
                    name, _, value = line.strip().partition("=")
                    if name == "out_time_us" and value.isdigit():
                        done = int(value) / 1e6
                        if job.seconds:
                            job.progress = min(0.99, done / job.seconds)
                        long = done > MAX_MINUTES * 60 + 1      # for files that do not say how long they are
                        if long:
                            break
            finally:
                timer.cancel()
                if long or job.cancelled:
                    process.kill()
                process.stdout.close()
                code = process.wait()
        problems = report.read_text(errors="replace")
        report.unlink()
        if late.is_set():
            raise ConvertError(f"It took more than {CONVERT_SECONDS // 60} minutes")
        if long:
            raise ConvertError(TOO_LONG.format(MAX_MINUTES))
        if code or not done:
            log.warning("ffmpeg could not convert job %s: %s", job.id, problems[-2000:])
            raise ConvertError(BROKEN)
        if problems:
            log.warning("ffmpeg had trouble with job %s: %s", job.id, problems[-2000:])
            job.note = "Part of this file is damaged, so some of the sound may be missing."
        return out


maker = Mp3Maker()
router = APIRouter(prefix="/api/mp3", tags=["MP4 to MP3"])


def _save(upload: UploadFile, path: Path) -> None:
    if (upload.size or 0) > MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"The file is over {MAX_BYTES >> 20} MB")
    with path.open("wb") as f:
        shutil.copyfileobj(upload.file, f, 1 << 20)


@router.post("/jobs", status_code=202)
def create_job(file: UploadFile = File(...), kbps: int = Form(192)):
    if kbps not in KBPS:
        raise HTTPException(status_code=400, detail="Quality must be 128, 192 or 320 kbps")
    name = Path(file.filename or "video")
    if name.suffix.lower() not in TYPES:
        raise HTTPException(status_code=400, detail=WRONG_TYPE)

    folder = Path(tempfile.mkdtemp(prefix="ai-music-mp3-"))
    try:
        source = folder / "source"      # ffmpeg recognises the format by content; the upload's name is never used on disk
        _save(file, source)
        seconds, rate = probe(source)
        if seconds > MAX_MINUTES * 60:
            raise HTTPException(status_code=400, detail=TOO_LONG.format(MAX_MINUTES))
        job = Mp3Job("mp3", "", "", name.stem, folder, source, kbps=kbps, seconds=seconds,
                     rate=rate if rate in RATES else 48000)
        maker.submit(job)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return job.view()


@router.get("/jobs/{job_id}")
def read_job(job_id: str):
    return maker.get(job_id).view()


@router.get("/jobs/{job_id}/{track}.mp3")
def read_track(job_id: str, track: str):
    job = maker.get(job_id)
    if track not in job.outputs:
        raise HTTPException(status_code=404, detail="Track not found")
    return FileResponse(job.outputs[track], media_type="audio/mpeg", filename=f"{job.name}.mp3")


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str):
    maker.cancel(job_id)
    return {"status": "deleted"}
