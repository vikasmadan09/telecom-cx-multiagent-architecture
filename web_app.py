from http.cookies import SimpleCookie
import json
import os
import re
import uuid

from fastapi.responses import HTMLResponse
from google.adk.cli.fast_api import get_fast_api_app
import httpx

BACKEND_URL = os.getenv("TELECOM_BACKEND_URL", "http://localhost:8000").rstrip("/")
COOKIE_NAME = "adk_visitor_id"
_VISITOR_ID_RE = re.compile(r"^[a-f0-9]{32}$")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes", "on")

allow_origins = [o.strip() for o in os.getenv("ALLOW_ORIGINS", "*").split(",") if o.strip()]
adk_app = get_fast_api_app(agents_dir=".", web=True, allow_origins=allow_origins)


@adk_app.get("/insights", response_class=HTMLResponse, include_in_schema=False)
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


def _extract_visitor_id(headers: list[tuple[bytes, bytes]]) -> tuple[str, bool]:
    """Return (visitor_id, is_new) from the request Cookie header."""
    for name, value in headers:
        if name.lower() == b"cookie":
            cookie = SimpleCookie()
            cookie.load(value.decode("latin-1"))
            morsel = cookie.get(COOKIE_NAME)
            if morsel and _VISITOR_ID_RE.match(morsel.value):
                return morsel.value, False
    return uuid.uuid4().hex, True


def _visitor_cookie_value(visitor_id: str) -> str:
    """Build a browser-isolation cookie; enable Secure when served over HTTPS."""
    secure_attribute = "; Secure" if COOKIE_SECURE else ""
    return f"{COOKIE_NAME}={visitor_id}; Path=/; HttpOnly; SameSite=Lax{secure_attribute}"


def _rewrite_user_path(path: str, visitor_id: str) -> str:
    """Rewrite ADK's default /users/user path segment to the visitor's isolated ID."""
    # Enforce the cookie identity for every ADK user-scoped route, not only the default "user".
    # This covers paths such as /apps/{app}/users/{user}/sessions and /users/{user}.
    return re.sub(r"(/users/)[^/]+", lambda match: match.group(1) + visitor_id, path)


class VisitorSessionIsolationMiddleware:
    """ASGI middleware that isolates ADK Web UI sessions per browser via an HttpOnly cookie."""

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.asgi_app(scope, receive, send)
            return

        headers = list(scope.get("headers", []))
        visitor_id, is_new = _extract_visitor_id(headers)

        orig_path = scope.get("path", "")
        new_path = _rewrite_user_path(orig_path, visitor_id)
        if new_path != orig_path:
            scope = dict(scope)
            scope["path"] = new_path
            scope["raw_path"] = new_path.encode("utf-8")

        # Rewrite user_id / userId in JSON body for /run and /run_sse
        if scope["type"] == "http" and scope.get("method") == "POST" and orig_path in ("/run", "/run_sse"):
            body_chunks = []
            more_body = True
            while more_body:
                message = await receive()
                if message["type"] == "http.request":
                    body_chunks.append(message.get("body", b""))
                    more_body = message.get("more_body", False)
                else:
                    more_body = False

            raw_body = b"".join(body_chunks)
            try:
                data = json.loads(raw_body)
                if isinstance(data, dict):
                    # Never trust a caller-supplied ADK user identity; bind runs to this browser.
                    # Always set the identity, including when the caller omits it and ADK's
                    # default identity would otherwise be used.
                    data["user_id"] = visitor_id
                    if "userId" in data:
                        data["userId"] = visitor_id
                    raw_body = json.dumps(data).encode("utf-8")
            except (ValueError, UnicodeDecodeError):
                pass

            updated_headers = [
                (k, v) for k, v in headers if k.lower() != b"content-length"
            ]
            updated_headers.append((b"content-length", str(len(raw_body)).encode("latin-1")))
            scope = dict(scope)
            scope["headers"] = updated_headers

            orig_receive = receive
            sent_body = False

            async def wrapped_receive():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": raw_body, "more_body": False}
                return await orig_receive()

            receive = wrapped_receive

        async def wrapped_send(message):
            if is_new and scope["type"] == "http" and message["type"] == "http.response.start":
                resp_headers = list(message.get("headers", []))
                resp_headers.append((b"set-cookie", _visitor_cookie_value(visitor_id).encode("latin-1")))
                message = dict(message)
                message["headers"] = resp_headers
            await send(message)

        await self.asgi_app(scope, receive, wrapped_send)


app = VisitorSessionIsolationMiddleware(adk_app)
