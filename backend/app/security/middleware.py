"""Protection applied to every API request and response (Step 8).

BodyLimit      refuses request bodies that are too big before they fill the server's memory: 1 MB for
               normal requests, MAX_UPLOAD_MB (+1 MB for the form fields) for document uploads. It checks
               the declared size first, and also counts the bytes as they arrive, because a client can
               leave out the size or lie about it.
SecurityHeaders adds headers that tell the browser to be strict with API responses: never guess a
               file's type, never show the API inside another site's frame, never cache personal data,
               and (in production) only ever use HTTPS.

Both are plain ASGI middleware: they do not buffer responses, so file downloads still stream.
"""

from fastapi import HTTPException, status

from app.config import get_settings

NORMAL_LIMIT = 1024 * 1024
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")   # the interactive docs need scripts and styles from a CDN


def _too_large(limit: int) -> HTTPException:
    return HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                         f"The request is larger than {limit // (1024 * 1024)} MB.")


class BodyLimit:
    def __init__(self, app):
        self.app = app

    def _limit(self, scope) -> int:
        if scope["method"] == "POST" and scope["path"].rstrip("/") == "/documents":
            return (get_settings().max_upload_mb + 1) * 1024 * 1024
        return NORMAL_LIMIT

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self._limit(scope)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            body = b'{"detail":"The request is too large."}'
            await send({"type": "http.response.start", "status": 413,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        received = 0

        async def counted_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _too_large(limit)   # handled by FastAPI like any other 413
            return message

        await self.app(scope, counted_receive, send)


class SecurityHeaders:
    def __init__(self, app):
        self.app = app
        s = get_settings()
        self.base = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"cross-origin-opener-policy", b"same-origin"),
            (b"cross-origin-resource-policy", b"same-site"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
        ]
        if s.is_production:
            self.base.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        extra = list(self.base)
        if not path.startswith(DOCS_PATHS):
            # The API only ever returns data, never pages: it may load nothing and be framed by nobody.
            extra.append((b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"))
            extra.append((b"cache-control", b"no-store"))

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [(k, v) for k, v in extra if k not in names]
            await send(message)

        await self.app(scope, receive, send_with_headers)
