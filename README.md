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

Song Maker needs `ace-server` from [acestep.cpp](https://github.com/ServeurpersoCom/acestep.cpp), running on the same
computer as the backend. If the backend runs in WSL, do these steps in WSL too: there, `127.0.0.1` is usually not the
Windows one.

1. Look at the model folder. For example, in WSL, `F:\Models\ACE-Step-1.5` is `/mnt/f/Models/ACE-Step-1.5`.

   ```bash
   ls -lh /mnt/f/Models/ACE-Step-1.5
   ```

   It must hold GGUF files: a DiT (`acestep-v15-turbo-….gguf`), a text encoder (`Qwen3-Embedding-0.6B-….gguf`) and
   `vae-BF16.gguf`. A language model (`acestep-5Hz-lm-….gguf`) is optional: it writes lyrics and analyses songs.
   Files ending in `.safetensors` do not work; get the GGUF ones from
   [Serveurperso/ACE-Step-1.5-GGUF](https://huggingface.co/Serveurperso/ACE-Step-1.5-GGUF).

2. Get the source, at the version Song Maker was written for:

   ```bash
   git clone https://github.com/ServeurpersoCom/acestep.cpp ~/acestep.cpp && cd ~/acestep.cpp && git checkout dea01b490beb0a58dfd6d4b8d37bfb8392236176 && git submodule update --init
   ```

3. Build it. This is other people's code: read it first if you have doubts. It needs `cmake` and a C++ compiler, and the
   CUDA toolkit for an NVIDIA card (the script expects it in `/usr/local/cuda`):

   ```bash
   ./buildcuda.sh
   ```

   Without an NVIDIA card use `./buildvulkan.sh` or, much slower, `./buildcpu.sh`.

4. Start it, and leave it running:

   ```bash
   ~/acestep.cpp/build/ace-server --host 127.0.0.1 --port 8085 --models /mnt/f/Models/ACE-Step-1.5
   ```

5. Open Song Maker. The "ACE-Step is not running" message goes away by itself within a few seconds.

Do not use its own `server.sh` or `server.cmd` as they are: they listen on every network interface. If the engine is at another address,
set `ACE_STEP_URL` before starting the backend.

To try the page without the model, `python backend/tests/fake_ace.py` answers in its place with test tones.

## Test

```bash
pip install pytest httpx && cd backend && python -m pytest tests
```

Set `REAL_MODELS=1` to also run the real models.
