"""The app's local server: it serves the page and talks to it over a WebSocket.

It is for one user on one computer. It listens on 127.0.0.1 only, which other computers cannot
reach, and it turns away other web sites that are open in the same browser, which could.
"""

import logging
import mimetypes
import socket
import time
import webbrowser
from collections.abc import Awaitable, Callable
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from interviewer import __version__
from interviewer.logs import log_event
from interviewer.protocol import Error, Hello, ServerMessage, client_message

HOST = "127.0.0.1"
STATIC = Path(__file__).parent / "static"
# How long Ctrl+C waits for connections to close.
STOP_SECONDS = 2


class ServerError(Exception):
    """The server cannot start. The message is written for the user."""


def create_app() -> FastAPI:
    # Windows takes these from the registry, where another program may have changed them. The
    # browser runs no script that is served as another type.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # A web site can point its own name at 127.0.0.1, but the browser still sends that name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.middleware("http")(_always_check_for_a_new_version)
    app.add_api_websocket_route("/ws", _talk)
    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


async def _always_check_for_a_new_version(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Else the browser may go on with the old page for days after an update of the app."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


async def _talk(websocket: WebSocket) -> None:
    # Browsers let any web site open a WebSocket to this computer, but say which site it is.
    if websocket.headers.get("origin") != f"http://{websocket.headers.get('host')}":
        log_event(logging.WARNING, "ws.refused", reason="not from the app's own page")
        await websocket.close()  # before it is accepted: the other side gets "403 Forbidden"
        return
    start = time.perf_counter()
    await websocket.accept()
    log_event(logging.INFO, "ws.connect")
    try:
        await _send(websocket, Hello(version=__version__))
        while True:
            await _send(websocket, _answer(await _receive(websocket)))
    except WebSocketDisconnect:
        pass
    finally:
        seconds = round(time.perf_counter() - start, 3)
        log_event(logging.INFO, "ws.disconnect", seconds=seconds)


async def _receive(websocket: WebSocket) -> str | bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message["code"])
    data: str | bytes = message.get("text") or message.get("bytes") or ""
    return data


async def _send(websocket: WebSocket, message: ServerMessage) -> None:
    await websocket.send_text(message.model_dump_json())


def _answer(data: str | bytes) -> ServerMessage:
    try:
        message = client_message.validate_json(data)
    except ValidationError as error:
        # Without the message itself, which can hold what the user said.
        log_event(logging.WARNING, "ws.message.refused", problems=error.error_count())
        return Error(message="The app did not understand a message from its page.")
    # R36 answers text; audio and interrupt come with the voice interview.
    return Error(message=f"The app cannot do anything with {message.type} yet.")


def serve(port: int) -> None:
    """Run the app until Ctrl+C, and open it in the browser."""
    url = f"http://{HOST}:{port}"
    try:
        listener = socket.create_server((HOST, port))
    except OSError as error:
        log_event(logging.ERROR, "server.start_error", port=port, error=error.strerror)
        raise ServerError(
            f"cannot use port {port}: {error.strerror}. If the app is running already, open {url}. "
            "If another program uses the port, set another one as port in interviewer.toml"
        ) from error
    with listener:
        log_event(logging.INFO, "server.start", url=url)
        print(f"The app is at {url}")
        print("Press Ctrl+C to stop it.", flush=True)
        # The port is open, so the browser waits for the server if it is the faster one.
        webbrowser.open(url)
        config = uvicorn.Config(
            create_app(),
            log_config=None,
            access_log=False,
            timeout_graceful_shutdown=STOP_SECONDS,
        )
        uvicorn.Server(config).run(sockets=[listener])
