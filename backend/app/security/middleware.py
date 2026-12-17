from fastapi import HTTPException, status

from app.config import get_settings

NORMAL_LIMIT = 1024 * 1024
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


def _too_large(limit: int) -> HTTPException:
    return HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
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
                    raise _too_large(limit)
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
            extra.append((b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"))
            extra.append((b"cache-control", b"no-store"))

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [(k, v) for k, v in extra if k not in names]
            await send(message)

        await self.app(scope, receive, send_with_headers)

