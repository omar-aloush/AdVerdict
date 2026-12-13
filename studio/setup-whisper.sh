#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p local
target=local/ggml-base.bin
hash=465707469ff3a37a2b9b8d8f89f2f99de7299dac
if [ -f "$target" ] && [ "$(shasum "$target" | cut -d' ' -f1)" = "$hash" ]; then exit 0; fi
temp=$(mktemp local/download.XXXXXX)
trap 'rm -f "$temp"' EXIT
curl --fail --location --retry 2 --output "$temp" 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin'
echo "$hash  $temp" | shasum -c -
mv "$temp" "$target"
