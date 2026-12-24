# AI-Music

- **MIDI**: generate, remix and edit MIDI sequences, from templates or from a tune played on the
  keyboard (screen, computer keys or a MIDI keyboard). Melodies are written by Google Magenta's MusicVAE in the
  browser; the bass line and drums come from built-in patterns.
- **Song Maker**: make a song from a description, remix it, redo a section, extend it, or find its tempo and key.
  Uses [ACE-Step 1.5](https://huggingface.co/ACE-Step/Ace-Step1.5) through a separate program (see below).
- **Audio Studio**: split a song into vocals and backing track, clean a voice recording, or keep or
  mute one speaker. Uses [HarmoChrono](backend/harmochrono/SOURCE.md).

## Run

Backend (Python 3.10+), on port 8000:

```bash
cd backend && pip install -r requirements.txt && python main.py
```

Web page, on port 3000:

```bash
npm install && npm start
```

Audio Studio downloads each model from Hugging Face the first time it is used. The weights are licensed for **non-commercial use only** (CC BY-NC-SA 4.0).

### Song Maker's engine

Song Maker needs `ace-server` from [acestep.cpp](https://github.com/ServeurpersoCom/acestep.cpp) running on the same
computer. Its README explains how to build it. The model folder must hold GGUF files: a DiT (`acestep-v15-turbo-…`), a
text encoder (`Qwen3-Embedding-0.6B-…`) and `vae-BF16`. With a language model (`acestep-5Hz-lm-…`) it can also write
lyrics and analyse songs.

```bash
ace-server --host 127.0.0.1 --port 8085 --models <folder with the GGUF files>
```

Do not use its `server.cmd` as it is: that one listens on every network interface. If the engine is at another address,
set `ACE_STEP_URL` before starting the backend.

To try the page without the model, `python backend/tests/fake_ace.py` answers in its place with test tones.

## Test

```bash
pip install pytest httpx && cd backend && python -m pytest tests
```

Set `REAL_MODELS=1` to also run the real models.
