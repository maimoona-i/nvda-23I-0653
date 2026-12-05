#!/bin/sh
set -eu
mkdir -p /app/models /app/mlruns /evidence
if [ -z "$(find /app/models -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]; then
  cp -a /seed/models/. /app/models/
fi
if [ -z "$(find /app/mlruns -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]; then
  cp -a /seed/mlruns/. /app/mlruns/
fi
exec "$@"
