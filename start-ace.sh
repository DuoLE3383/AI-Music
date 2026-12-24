#!/usr/bin/env bash
# Builds ACE-Step's engine (acestep.cpp's ace-server) the first time, then runs it for Song Maker.
#   ./start-ace.sh <folder with the GGUF files> [--rebuild]
# It never uses sudo and never deletes anything: when a tool is missing it prints the command to run.
set -euo pipefail

REPO=https://github.com/ServeurpersoCom/acestep.cpp
COMMIT=dea01b490beb0a58dfd6d4b8d37bfb8392236176 # the version Song Maker was written for
SRC=${ACE_SRC:-$HOME/acestep.cpp}
PORT=${ACE_PORT:-8085}

stop() { echo "$*" >&2; exit 1; }

models='' rebuild=''
for arg in "$@"; do
  case $arg in
    --rebuild) rebuild=1 ;;
    -*) stop "Unknown option: $arg" ;;
    *) models=$arg ;;
  esac
done
[ -n "$models" ] || stop "Usage: $0 <folder with the GGUF files> [--rebuild]"
[ -d "$models" ] || stop "No such folder: $models"
for kind in 'acestep-v15-' 'Qwen3-Embedding-' 'vae-'; do
  compgen -G "$models/$kind*.gguf" >/dev/null || stop "$models has no $kind….gguf"
done

# An NVIDIA card is only useful with the CUDA compiler, which is a separate install
PATH=$PATH:/usr/lib/wsl/lib:/usr/local/cuda/bin
kind=cpu
if nvidia-smi -L 2>/dev/null; then
  if command -v nvcc >/dev/null; then
    kind=cuda
  else
    echo "There is an NVIDIA card but no CUDA toolkit, so this uses the processor, which is slow."
    echo "To use the card: install the toolkit (https://developer.nvidia.com/cuda-downloads, choose WSL-Ubuntu"
    echo "when in WSL), then run this again."
  fi
else
  echo "No NVIDIA card found: using the processor, which is slow. Try a 10-second song first."
  echo "With an AMD or Intel card, start-ace.ps1 is faster (see the README)."
fi

build=$SRC/build-$kind
if [ -n "$rebuild" ] || [ ! -x "$build/ace-server" ]; then
  for tool in git cmake g++ pkg-config; do
    command -v "$tool" >/dev/null || stop "$tool is missing. Run:
  sudo apt update && sudo apt install -y git cmake build-essential pkg-config libopenblas-dev"
  done
  if [ "$kind" = cpu ]; then
    pkg-config --exists openblas || stop "OpenBLAS is missing. Run:
  sudo apt update && sudo apt install -y libopenblas-dev"
    options=(-DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS)
  else
    options=(-DGGML_CUDA=ON "-DCMAKE_CUDA_COMPILER=$(command -v nvcc)")
  fi
  [ -d "$SRC" ] || git clone "$REPO" "$SRC"
  [ -d "$SRC/.git" ] || stop "$SRC exists but is not a git checkout. Set ACE_SRC to another folder."
  if [ "$(git -C "$SRC" rev-parse HEAD)" != "$COMMIT" ]; then
    git -C "$SRC" cat-file -e "$COMMIT^{commit}" 2>/dev/null || git -C "$SRC" fetch origin "$COMMIT"
    git -C "$SRC" checkout "$COMMIT"
  fi
  git -C "$SRC" submodule update --init
  cmake -S "$SRC" -B "$build" -DCMAKE_BUILD_TYPE=Release "${options[@]}"
  cmake --build "$build" --config Release --target ace-server -j "$(nproc)"
fi

echo "Starting ACE-Step ($kind) on port $PORT. Leave this window open; Ctrl+C stops it."
# only this computer can reach it
exec "$build/ace-server" --host 127.0.0.1 --port "$PORT" --models "$models"
