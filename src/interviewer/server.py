"""The app's local server: it serves the page and talks to it over a WebSocket.

It is for one user on one computer. It listens on 127.0.0.1 only, which other computers cannot
reach, and it turns away other web sites that are open in the same browser, which could.

The page reads and changes the topic trees over HTTP, under /api.
"""

import logging
import mimetypes
import socket
import time
import webbrowser
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.requests import HTTPConnection

from interviewer import __version__
from interviewer.config import Settings
from interviewer.ingest import ContentError
from interviewer.logs import log_event
from interviewer.protocol import Error, Hello, ServerMessage, client_message
from interviewer.tree import TreeError
from interviewer.tree_edit import (
    EditRefused,
    NoTree,
    TreeEdit,
    TreeView,
    read_edit,
    read_tree,
    save_edit,
    tree_names,
)

HOST = "127.0.0.1"
STATIC = Path(__file__).parent / "static"
# How long Ctrl+C waits for connections to close.
STOP_SECONDS = 2


class ServerError(Exception):
    """The server cannot start. The message is written for the user."""


def create_app(content_dir: Path) -> FastAPI:
    # Windows takes these from the registry, where another program may have changed them. The
    # browser runs no script that is served as another type.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # A web site can point its own name at 127.0.0.1, but the browser still sends that name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.middleware("http")(_only_the_page_changes_things)
    app.middleware("http")(_always_check_for_a_new_version)
    for error, status in ((NoTree, 404), (EditRefused, 422), (TreeError, 409), (ContentError, 409)):
        app.add_exception_handler(error, partial(_explain, status))
    _add_tree_api(app, content_dir)
    app.add_api_websocket_route("/ws", _talk)
    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def _add_tree_api(app: FastAPI, content_dir: Path) -> None:
    # Not async: they read files, and wait for an ingest that is replacing them.
    @app.get("/api/trees")
    def names() -> list[str]:
        return tree_names(content_dir)

    @app.get("/api/trees/{name}")
    def read(name: str) -> TreeView:
        return read_tree(content_dir, name)

    @app.put("/api/trees/{name}")
    def save(name: str, edit: Annotated[TreeEdit, Depends(_edit)]) -> TreeView:
        return save_edit(content_dir, name, edit)


async def _edit(request: Request) -> TreeEdit:
    return read_edit(await request.body())


def _explain(status: int, request: Request, error: Exception) -> Response:
    return JSONResponse({"error": str(error)}, status)


def _from_the_page(connection: HTTPConnection) -> bool:
    """Browsers let any web site send to this computer, but say which site it is."""
    return connection.headers.get("origin") == f"http://{connection.headers.get('host')}"


async def _only_the_page_changes_things(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if request.method not in ("GET", "HEAD") and not _from_the_page(request):
        log_event(logging.WARNING, "http.refused", reason="not from the app's own page")
        return JSONResponse({"error": "Only the app's own page can change something."}, 403)
    return await call_next(request)


async def _always_check_for_a_new_version(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Else the browser may go on with the old page for days after an update of the app."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


async def _talk(websocket: WebSocket) -> None:
    if not _from_the_page(websocket):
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


def serve(settings: Settings) -> None:
    """Run the app until Ctrl+C, and open it in the browser."""
    port = settings.port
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
            create_app(settings.content_dir),
            log_config=None,
            access_log=False,
            timeout_graceful_shutdown=STOP_SECONDS,
        )
        uvicorn.Server(config).run(sockets=[listener])
