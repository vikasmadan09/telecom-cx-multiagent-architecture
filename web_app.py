import os

from fastapi.responses import HTMLResponse
from google.adk.cli.fast_api import get_fast_api_app
import httpx

BACKEND_URL = os.getenv("TELECOM_BACKEND_URL", "http://localhost:8000").rstrip("/")

allow_origins = [o.strip() for o in os.getenv("ALLOW_ORIGINS", "*").split(",") if o.strip()]
app = get_fast_api_app(agents_dir=".", web=True, allow_origins=allow_origins)


@app.get("/insights", response_class=HTMLResponse, include_in_schema=False)
async def insights_proxy():
    """Serve the CX Insights dashboard on the same public port as the ADK Web UI."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{BACKEND_URL}/insights")
            return HTMLResponse(content=resp.text, status_code=resp.status_code)
    except httpx.RequestError:
        return HTMLResponse(
            content="<h3>CX Insights backend is starting up. Please refresh in a few seconds.</h3>",
            status_code=503,
        )
