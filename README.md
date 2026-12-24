# AI-Music

- **MIDI**: generate, remix and edit MIDI sequences, from templates or from a tune played on the
  keyboard (screen, computer keys or a MIDI keyboard). Melodies are written by Google Magenta's MusicVAE in the
  browser; the bass line and drums come from built-in patterns.
- **Song Maker**: make a song from a description, remix it, redo a section, extend it, or find its tempo and key.
  Uses [ACE-Step 1.5](https://huggingface.co/ACE-Step/Ace-Step1.5) through a separate program (see below).
- **Audio Studio**: split a song into vocals and backing track, clean a voice recording, or keep or
  mute one speaker. Uses [HarmoChrono](backend/harmochrono/SOURCE.md).
  It also saves the sound of a video as an MP3; that needs [ffmpeg](https://ffmpeg.org/download.html) (`winget install Gyan.FFmpeg`).

## Run

Backend (Python 3.10+), on port 3940:

```bash
cd backend && pip install -r requirements.txt && python main.py
```

Web page, on port 3939:

```bash
npm install && npm start
```

Audio Studio downloads each model from Hugging Face the first time it is used. The weights are licensed for **non-commercial use only** (CC BY-NC-SA 4.0).

**Graphics card (optional, Windows):** Music Splitter and Voice Clean's high quality run about 3 times faster on a
DirectX 12 card (measured on an RX 580) after the steps in [requirements-gpu.txt](backend/requirements-gpu.txt), with
`AUDIO_STUDIO_GPU=1`. They take turns with Song Maker on the card, and any error there falls back to the processor.

### Song Maker's engine

Song Maker needs `ace-server` from [acestep.cpp](https://github.com/ServeurpersoCom/acestep.cpp) on the same computer as
the backend, and its GGUF model files from
[Serveurperso/ACE-Step-1.5-GGUF](https://huggingface.co/Serveurperso/ACE-Step-1.5-GGUF): a DiT
(`acestep-v15-turbo-….gguf`), a text encoder (`Qwen3-Embedding-0.6B-….gguf`) and `vae-BF16.gguf`. A language model
(`acestep-5Hz-lm-….gguf`) is optional: it writes lyrics and analyses songs. `.safetensors` files do not work.

**On Windows** (AMD, Intel or NVIDIA card, through Vulkan) press **Start ACE-Step** in Song Maker. It listens on
`127.0.0.1:3941` only, and ends when you press **Stop ACE-Step**, after 15 idle minutes, or when the backend ends. It
never starts with Windows. The button runs `F:\acestep.cpp\build-vulkan\Release\ace-server.exe` with the models in
`F:\Models\ACE-Step-1.5`; for other places set `ACE_STEP_PROGRAM` and `ACE_STEP_MODELS` before starting the backend.

To build it, or to run it in a window of its own instead:

```powershell
powershell -ExecutionPolicy Bypass -File start-ace.ps1
```

The first run downloads the acestep.cpp source at a fixed version and compiles it with at most 24 threads; later runs
just start it. The source is other people's code: read it first if you have doubts. When a tool is missing the script
prints the command that installs it. Other folders go in `-Models` and `-Source`.

Do not start acestep.cpp with its own `server.sh` or `server.cmd`: they listen on every network interface.

#### Linux, or a backend in WSL

`./start-ace.sh /path/to/models` does the same there; leave its window open. It uses the processor, which is slow, unless
the computer has an NVIDIA card with its toolkit. A backend in WSL reaches an engine on Windows only with mirrored
networking (`networkingMode=mirrored` in `.wslconfig`). If the engine is at another address, set `ACE_STEP_URL` before
starting the backend.

To try the page without the model, `python backend/tests/fake_ace.py` answers in its place with test tones.

## Test

```bash
pip install pytest httpx && cd backend && python -m pytest tests
```

Set `REAL_MODELS=1` to also run the real models.
