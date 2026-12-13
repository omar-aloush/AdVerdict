#!/bin/zsh
set -e
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if curl -fsS http://127.0.0.1:8765/api/settings >/dev/null 2>&1; then
  open http://127.0.0.1:8765
  exit
fi
if [[ ! -x .venv/bin/python ]]; then
  uv venv --python 3.13 .venv
  uv pip install -r requirements.lock
fi
uv pip install --python .venv/bin/python -r ../code/requirements.txt
.venv/bin/python ../code/setup_models.py
./setup-whisper.sh
if [[ ! -f dist/index.html ]]; then
  npm ci
  npm run build
fi
(sleep 2; open http://127.0.0.1:8765) &
exec .venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8765 --no-access-log
