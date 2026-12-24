# HarmoChrono source

Unmodified copy of the runtime from https://github.com/DuoLE3383/HarmoChrono
(fork of https://github.com/vovanphuc/HarmoChrono), version 1.2.0, commit `7d26516`.

Left out: the PyTorch model and ONNX exporter (`modeling_torch.py`, `block.py`), the CLI, the
Chrome extension and the integrations. AI-Music does not use them.

- Code: Apache 2.0, see `LICENSE`.
- Pretrained weights, downloaded from Hugging Face on first use: **non-commercial**
  (CC BY-NC-SA 4.0), see `WEIGHTS_LICENSE.md`.

To update, copy the same files again and change the commit above. Keep AI-Music's own code in
`backend/audio_tools.py`.
