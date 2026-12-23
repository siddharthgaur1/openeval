#!/bin/bash
# fetch_model.sh <fp16|q8_0|q4_k_m> <dir>: download one GGUF of the benchmark model.
# Pinned to a commit and a checksum, so a changed upstream file fails instead of changing results.
set -euo pipefail
revision=9217f5db79a29953eb74d5343926648285ec7e67
case $1 in
  fp16) sha=8e0ae26000627ed62de0e78e41860af70094558b9d2913385c842a6aa06cf3fc ;;
  q8_0) sha=ca59ca7f13d0e15a8cfa77bd17e65d24f6844b554a7b6c12e07a5f89ff76844e ;;
  q4_k_m) sha=74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db ;;
  *) echo "unknown quantization: $1" >&2; exit 1 ;;
esac
file=qwen2.5-0.5b-instruct-$1.gguf
mkdir -p "$2"
[ -f "$2/$file" ] || curl -fL --retry 5 --retry-all-errors -sS -o "$2/$file" \
  "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/$revision/$file"
echo "$sha  $2/$file" | sha256sum -c
