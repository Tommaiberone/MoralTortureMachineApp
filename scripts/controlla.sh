#!/usr/bin/env bash
# Single check for Moral Torture Machine: run it before every commit; the automatic publishing runs it too.
# Only a person may change it (REGOLE-COMUNI.md): a weekly run must not be able to weaken the checks.
set -euo pipefail
cd "$(dirname "$0")/.."

# Backend: every test module, by name, from the repository root (as deploy.yml runs them).
if [ -n "${CI:-}" ]; then
  python -m pip install --quiet --disable-pip-version-check -r backend/requirements.txt
  PY=python
else
  PY=
  for candidate in backend/.venv/bin/python backend/.venv/Scripts/python.exe; do
    if [ -x "$candidate" ]; then PY=$candidate; break; fi
  done
  if [ -z "$PY" ]; then
    # no repository virtualenv (a cloud session, a fresh clone): one outside the repository
    VENV="${TMPDIR:-/tmp}/mtm-backend-venv"
    [ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r backend/requirements.txt
    PY="$VENV/bin/python"
  fi
fi
MODULES=()
for f in backend/tests/test_*.py; do m=${f%.py}; MODULES+=("${m//\//.}"); done
AWS_ENDPOINT_URL=http://127.0.0.1:9 AWS_MAX_ATTEMPTS=1 "$PY" -m unittest "${MODULES[@]}"

# Frontend: the same pnpm install flag as deploy.yml, so the check builds what the deploy builds.
# Never commit the pnpm-lock.yaml changes this install may make.
cd frontend
pnpm install --no-frozen-lockfile
pnpm lint
pnpm build:prod
