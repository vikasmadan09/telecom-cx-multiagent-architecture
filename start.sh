#!/usr/bin/env bash
set -e

# 1. Start FastAPI OSS/BSS/NOC Enterprise Backend (Port 8000)
uvicorn backend:app --host 0.0.0.0 --port 8000 &

# 2. Start FastMCP Tool & Security Gateway (Port 8001)
python3 mcp_server.py &

# Wait briefly for backend & MCP ports to initialize
sleep 3

# 3. Start Google ADK Web UI in foreground (Port 7860 for Hugging Face Spaces / Cloud Run)
exec adk web --host 0.0.0.0 --port ${PORT:-7860}
