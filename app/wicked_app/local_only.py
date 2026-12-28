from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


LOCAL_NAMES = {"127.0.0.1", "localhost"}
READ_METHODS = {"GET", "HEAD", "OPTIONS"}


class LocalOnly:
    """Answers only the pages of the app itself. Without this, any website could send orders to the app."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and _is_foreign(scope["method"], Headers(scope=scope)):
            await PlainTextResponse("The app answers only to this PC.", status_code=403)(scope, receive, send)
            return

        async def send_unframed(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Content-Security-Policy"] = "frame-ancestors 'none'"
            await send(message)

        await self._app(scope, receive, send_unframed)


def _is_foreign(method: str, headers: Headers) -> bool:
    host, origin = headers.get("host", ""), headers.get("origin")
    if urlsplit(f"//{host}").hostname not in LOCAL_NAMES:
        return True
    return method not in READ_METHODS and origin is not None and urlsplit(origin).netloc != host
