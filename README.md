# AI-Music

- **MIDI**: generate, remix and edit MIDI sequences.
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

## Test

```bash
pip install pytest httpx && cd backend && python -m pytest tests
```

Set `REAL_MODELS=1` to also run the real models.
