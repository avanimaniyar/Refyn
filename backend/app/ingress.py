import asyncio
from collections import deque
from time import monotonic

from fastapi import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.imports import FORM_LIMIT, bounded_stream, import_store
from app.ingestion.validation import ImportErrorResponse, limit_from_env

API = "/api/v1"
UPLOAD = f"{API}/datasets/import/preview"


class MinuteBudget:
    def __init__(self, maximum: int):
        self.maximum = maximum
        self.attempts: deque[float] = deque()

    def check(self) -> None:
        now = monotonic()
        while self.attempts and self.attempts[0] <= now - 60:
            self.attempts.popleft()
        if len(self.attempts) >= self.maximum:
            raise ImportErrorResponse(
                429, "RATE_LIMIT", "Too many attempts. Try again in a minute."
            )
        self.attempts.append(now)


class HostedIngress:
    def __init__(self, app: ASGIApp):
        self.app = app
        self.active = 0
        self.maximum = limit_from_env("MAX_API_REQUESTS", 12)
        self.work = asyncio.Semaphore(limit_from_env("MAX_DATA_REQUESTS", 1))
        self.sessions = MinuteBudget(limit_from_env("SESSION_ATTEMPTS_PER_MINUTE", 12))
        self.uploads = MinuteBudget(limit_from_env("UPLOAD_ATTEMPTS_PER_MINUTE", 12))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not path.startswith(API + "/")
            or path == API + "/health"
        ):
            await self.app(scope, receive, send)
            return
        if self.active >= self.maximum:
            await self.reject(
                scope,
                receive,
                send,
                ImportErrorResponse(
                    429, "REQUEST_BUSY", "Refyn is busy. Try again shortly."
                ),
            )
            return
        self.active += 1
        try:
            await self.dispatch(path, scope, receive, send)
        finally:
            self.active -= 1

    async def dispatch(
        self, path: str, scope: Scope, receive: Receive, send: Send
    ) -> None:
        request = Request(scope, receive)
        upload = path == UPLOAD and request.method == "POST"
        acquired = False
        app_receive = receive
        try:
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                origin = request.headers.get("origin")
                host = request.headers.get("host")
                # Render terminates HTTPS. Forwarded headers are ignored by the server.
                if origin is not None and origin != f"https://{host}":
                    raise ImportErrorResponse(
                        403, "ORIGIN_REQUIRED", "Use the Refyn workspace."
                    )
                if path == API + "/sessions" and request.method == "POST":
                    self.sessions.check()
                if upload:
                    self.uploads.check()
                    cap = import_store(request).limits.upload + 16_384
                    length = request.headers.get("content-length", "")
                    if (
                        length
                        and length.isascii()
                        and length.isdecimal()
                        and (len(length) > 16 or int(length) > cap)
                    ):
                        raise ImportErrorResponse(
                            413,
                            "UPLOAD_LIMIT",
                            "The request exceeds the size limit.",
                            max_bytes=cap,
                        )
                else:
                    body = b"".join(
                        [chunk async for chunk in bounded_stream(request, FORM_LIMIT)]
                    )

                    sent_body = False

                    async def replay_body():
                        nonlocal sent_body
                        if sent_body:
                            return await receive()
                        sent_body = True
                        return {
                            "type": "http.request",
                            "body": body,
                            "more_body": False,
                        }

                    app_receive = replay_body

            if path.startswith((API + "/datasets/", API + "/transformations/")):
                try:
                    async with asyncio.timeout(10):
                        await self.work.acquire()
                    acquired = True
                except TimeoutError as exc:
                    raise ImportErrorResponse(
                        429, "REQUEST_BUSY", "Refyn is busy. Try again shortly."
                    ) from exc
        except ImportErrorResponse as exc:
            await self.reject(scope, receive, send, exc)
            return

        try:
            await self.app(scope, app_receive, send)
        finally:
            if acquired:
                self.work.release()

    @staticmethod
    async def reject(
        scope: Scope, receive: Receive, send: Send, error: ImportErrorResponse
    ) -> None:
        headers = {"Cache-Control": "no-store"}
        if error.status == 429:
            headers["Retry-After"] = "60" if error.code == "RATE_LIMIT" else "2"
        await JSONResponse(
            {
                "error": {
                    "code": error.code,
                    "message": str(error),
                    "details": error.details,
                }
            },
            status_code=error.status,
            headers=headers,
        )(scope, receive, send)
