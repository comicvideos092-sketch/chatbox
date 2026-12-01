#!/usr/bin/env bash
set -euo pipefail
mkdir -p models
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
for model in kokoro-v1.0.int8.onnx voices-v1.0.bin; do
  if [[ ! -s "models/$model" ]]; then
    curl --fail --silent --show-error --location --retry 3 --max-time 90 \
      "$base/$model" --output "models/$model.download"
    mv "models/$model.download" "models/$model"
  fi
done
sha256sum --check models.sha256
