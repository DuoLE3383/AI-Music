"""A stand-in for acestep.cpp's ace-server: same endpoints and answer formats, no model.

Also runs by itself, to try the page without the model: python tests/fake_ace.py
"""
import io
import json
import time
import uuid

import numpy as np
import soundfile as sf
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

EDGE = "ace-batch-boundary"


def make_app(lm=True, seconds=0.0, fail=False):
    app = FastAPI()
    app.state.jobs, app.state.calls = {}, []
    state = app.state

    def start(body, kind):
        job = uuid.uuid4().hex[:16]
        state.jobs[job] = {"at": time.time() + seconds, "body": body, "kind": kind, "cancelled": False}
        return {"id": job}

    def mixed(parts):
        out = b"".join(f"--{EDGE}\r\nContent-Type: {kind}\r\n\r\n".encode() + body + b"\r\n" for kind, body in parts)
        return out + f"--{EDGE}--\r\n".encode()

    @app.get("/props")
    def props():
        return {"version": "fake", "models": {"lm": ["acestep-5Hz-lm-0.6B"] if lm else [], "embedding": ["qwen"],
                                              "dit": ["acestep-v15-base", "acestep-v15-turbo"], "vae": ["vae"]}}

    @app.post("/lm")
    async def write(request: Request):
        r = await request.json()
        state.calls.append(("lm", r, {}))
        made = {"lyrics": "[Verse]\nLa la la", "bpm": 128, "keyscale": "A minor", **{k: v for k, v in r.items() if v}}
        return start(json.dumps([{**made, "audio_codes": "1,2,3"}]).encode(), "application/json")

    @app.post("/synth")
    async def synth(request: Request):
        form = await request.form()
        r = json.loads(form["request"] if isinstance(form["request"], str) else await form["request"].read())
        audio = {k: await form[k].read() for k in ("audio", "ref_audio") if k in form}
        state.calls.append(("synth", r, audio))
        if not r.get("caption"):
            return JSONResponse({"error": "Caption is required"}, 400)
        length = sf.info(io.BytesIO(audio["audio"])).duration if audio else r["duration"]
        length = max(length, r.get("repainting_end", 0))
        parts = []
        for n in range(r["synth_batch_size"]):
            t = np.arange(int(48000 * length)) / 48000
            wav = io.BytesIO()
            sf.write(wav, 0.2 * np.sin(2 * np.pi * 220 * (n + 1) * t), 48000, format="WAV", subtype="PCM_24")
            parts += [("audio/wav", wav.getvalue()), ("application/octet-stream", b"\r\n\r\nlatent")]
        return start(mixed(parts), f"multipart/mixed; boundary={EDGE}")

    @app.post("/understand")
    async def understand(request: Request):
        form = await request.form()
        state.calls.append(("understand", {}, {"audio": await form["audio"].read()}))
        found = {"caption": "melodic trance", "bpm": 138, "keyscale": "F# minor", "timesignature": "4", "audio_codes": "1"}
        return start(mixed([("application/json", json.dumps([found]).encode())]), f"multipart/mixed; boundary={EDGE}")

    def status(job):
        return "cancelled" if job["cancelled"] else "running" if time.time() < job["at"] else "failed" if fail else "done"

    @app.get("/job")
    def read(id: str, result: int = 0):
        if id not in state.jobs:
            return JSONResponse({"error": "Job not found"}, 404)
        job = state.jobs[id]
        return Response(job["body"], media_type=job["kind"]) if result else {"status": status(job)}

    @app.post("/job")
    def stop(id: str, cancel: int = 0):
        state.jobs[id]["cancelled"] = bool(cancel)
        return {"status": "cancelled"}

    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(make_app(seconds=3), host="127.0.0.1", port=8085)
