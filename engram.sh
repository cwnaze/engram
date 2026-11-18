#!/usr/bin/env bash
# Start engram: ./engram.sh [--port N] [--no-browser]
cd "$(dirname "$0")" && exec uv run python -m engram "$@"
