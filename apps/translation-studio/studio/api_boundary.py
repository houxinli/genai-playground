"""Authentication and request limits apply before the API parses a body."""

import secrets

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .legacy_paths import MAX_FILE_BYTES

_SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
}


class APIBoundary:
    def __init__(self, app, token: str):
        self.app = app
        self.token = token.encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in _SECURITY_HEADERS.items():
                    headers[key] = value
            await send(message)

        path = scope["path"]
        root = scope.get("root_path", "")
        if root and path.startswith(root + "/"):
            path = path[len(root):]
        if path == "/api/v1" or path.startswith("/api/v1/"):
            headers = Headers(scope=scope)
            scheme, _, credential = headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not secrets.compare_digest(
                credential.encode("latin-1").strip(), self.token
            ):
                await JSONResponse(
                    {"detail": "请输入有效的访问密钥。"}, status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )(scope, receive, secure_send)
                return
            if scope["method"] in ("POST", "PUT", "PATCH"):
                await self._bounded_body(scope, receive, secure_send, headers.get("Content-Length"))
                return

        await self.app(scope, receive, secure_send)

    async def _bounded_body(self, scope, receive, send, content_length):
        oversized = JSONResponse({"detail": "请求正文超过 20 MiB。"}, status_code=413)
        if content_length:
            if not content_length.isascii() or not content_length.isdecimal():
                await JSONResponse({"detail": "正文长度无效。"}, status_code=400)(scope, receive, send)
                return
            length = content_length.lstrip("0")
            if len(length) > 8 or int(length or "0") > MAX_FILE_BYTES:
                await oversized(scope, receive, send)
                return

        body = bytearray()
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_FILE_BYTES:
                await oversized(scope, receive, send)
                return
            body.extend(chunk)
            more = message.get("more_body", False)

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            result, body = bytes(body), None
            return {"type": "http.request", "body": result}

        await self.app(scope, replay, send)
