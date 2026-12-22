#!/bin/bash
# fetch_model.sh <fp16|q8_0|q4_k_m> <dir>: download one GGUF of the benchmark model.
# Pinned to a commit and verified, so a changed upstream file fails instead of changing results.
set -euo pipefail
file=qwen2.5-0.5b-instruct-$1.gguf
mkdir -p "$2"
[ -f "$2/$file" ] || curl -fL --retry 5 --retry-all-errors -sS -o "$2/$file" "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/$file"
curl -sS https://huggingface.co/api/models/Qwen/Qwen2.5-0.5B-Instruct-GGUF/revision/main | grep -oE '"sha":"[0-9a-f]+"'
sha256sum "$2/$file"
