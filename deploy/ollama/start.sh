#!/bin/sh
set -eu

port=${PORT:-11434}
OLLAMA_HOST="[::]:$port" ollama serve &
server=$!
cleanup() {
    kill "$server" 2>/dev/null || true
    wait "$server" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' INT TERM

export OLLAMA_HOST="http://[::1]:$port"
remaining=60
until ollama list >/dev/null 2>&1; do
    if ! kill -0 "$server" 2>/dev/null || [ "$remaining" -eq 0 ]; then
        echo "Ollama did not start" >&2
        exit 1
    fi
    remaining=$((remaining - 1))
    sleep 1
done

for model in "${OLLAMA_MODEL-qwen3:1.7b}" "${PLAYBOOK_EMBED_MODEL:-nomic-embed-text}"; do
    [ -n "$model" ] || continue
    ollama show "$model" >/dev/null 2>&1 || ollama pull "$model"
done

wait "$server"
