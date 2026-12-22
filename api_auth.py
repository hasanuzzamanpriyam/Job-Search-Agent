"""Optional API-key auth + CORS helpers for connecting other apps.

Kept separate from app.py so the rules are unit-testable without starting
the server:

- No AGENT_API_KEY set  -> local-only development mode, requests pass.
  app.py still binds to 127.0.0.1 by default, so only your machine can
  reach it. Set a key before binding to any other host or deploying.
- AGENT_API_KEY set     -> every /api/* request (except /api/health)
  must send the key as `X-API-Key: <key>` or `Authorization: Bearer <key>`.
- CORS: browsers only let a web app on another origin (e.g. a React app
  on http://localhost:5173) call this API if that origin is listed in
  AGENT_ALLOWED_ORIGINS (comma-separated). Server-side callers (Laravel,
  Node) and mobile apps are not subject to CORS at all.
"""

from __future__ import annotations

import hmac


def is_authorized(headers, api_key: str) -> bool:
    """True if no key is configured, or the request carries the right key."""
    if not api_key:
        return True
    supplied = headers.get("X-API-Key") or ""
    if not supplied:
        auth = headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
    return bool(supplied) and hmac.compare_digest(supplied, api_key)


def parse_allowed_origins(raw: str) -> list[str]:
    return [origin.strip().rstrip("/") for origin in (raw or "").split(",")
            if origin.strip()]


def cors_origin(request_origin: str | None, allowed: list[str]) -> str | None:
    """The origin to echo in Access-Control-Allow-Origin, or None to omit it.

    "*" in the allowlist echoes any origin; only use that for local dev,
    never on a deployed service that holds personal data.
    """
    if not request_origin:
        return None
    origin = request_origin.rstrip("/")
    if origin in allowed or "*" in allowed:
        return origin
    return None
