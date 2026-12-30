#!/usr/bin/env bash
set -Eeuo pipefail

BACKEND_PID=""
MCP_PID=""
WEB_PID=""

cleanup() {
    local exit_code=$?
    trap - EXIT INT TERM
    for pid in "$WEB_PID" "$MCP_PID" "$BACKEND_PID"; do
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
        fi
    done
    for pid in "$WEB_PID" "$MCP_PID" "$BACKEND_PID"; do
        if [[ -n "$pid" ]]; then
            wait "$pid" 2>/dev/null || true
        fi
    done
    exit "$exit_code"
}
trap cleanup EXIT INT TERM

wait_for_http() {
    local name="$1" url="$2" pid="$3"
    for _ in $(seq 1 30); do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "$name exited before becoming ready." >&2
            return 1
        fi
        if python3 -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=1).read()' "$url" >/dev/null 2>&1; then
            echo "$name is ready."
            return 0
        fi
        sleep 1
    done
    echo "$name did not become ready within 30 seconds." >&2
    return 1
}

wait_for_tcp() {
    local name="$1" host="$2" port="$3" pid="$4"
    for _ in $(seq 1 30); do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "$name exited before becoming ready." >&2
            return 1
        fi
        if python3 -c 'import socket,sys; s=socket.create_connection((sys.argv[1],int(sys.argv[2])),timeout=1); s.close()' "$host" "$port" >/dev/null 2>&1; then
            echo "$name is ready."
            return 0
        fi
        sleep 1
    done
    echo "$name did not become ready within 30 seconds." >&2
    return 1
}

echo "Starting FastAPI OSS/BSS/NOC backend..."
uvicorn backend:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!
wait_for_http "Backend" "http://127.0.0.1:8000/healthz" "$BACKEND_PID"

echo "Starting FastMCP gateway..."
python3 mcp_server.py &
MCP_PID=$!
wait_for_tcp "FastMCP gateway" "127.0.0.1" "8001" "$MCP_PID"

echo "Starting ADK Web UI..."
uvicorn web_app:app --host 0.0.0.0 --port "${PORT:-7860}" &
WEB_PID=$!

# Exit and stop the other processes if any service exits unexpectedly.
set +e
wait -n "$BACKEND_PID" "$MCP_PID" "$WEB_PID"
service_exit=$?
set -e
echo "A required service exited (status $service_exit); stopping the container." >&2
exit "$service_exit"
