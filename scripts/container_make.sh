#!/bin/sh
set -eu
case "${1:-}" in
  test)
    shift || true
    python -m pytest -q "$@"
    ;;
  train)
    shift || true
    python -m src.ml_pipeline --snapshot all "$@"
    ;;
  *)
    echo "Container make shim supports: make test | make train" >&2
    exit 2
    ;;
esac
