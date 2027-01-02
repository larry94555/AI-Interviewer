"""The app's local server: it serves the page and talks to it over a WebSocket.

It is for one user on one computer. It listens on 127.0.0.1 only, which other computers cannot
reach, and it turns away other web sites that are open in the same browser, which could.

The page reads and changes the topic trees and the settings over HTTP, under /api, and reads the
results of the interviews there. Claude writes a part of a tree again and grades an interview in the
background, and the page asks how far it is. The interview goes over the WebSocket.
"""

import asyncio
import logging
import mimetypes
import socket
import time
import webbrowser
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.requests import HTTPConnection
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol

from interviewer import __version__
from interviewer.config import ConfigError, Settings
from interviewer.controller import Controller
from interviewer.ingest import ContentError
from interviewer.interview_store import InterviewError
from interviewer.jobs import Once
from interviewer.logs import log_event
from interviewer.microphone import Listening, SpeechModels, log_barge_in
from interviewer.model import ModelClient
from interviewer.model_config import ModelConfig
from interviewer.pipeline import Pipeline
from interviewer.protocol import (
    Audio,
    BargeIn,
    EndTurn,
    Error,
    Finish,
    Hello,
    Hold,
    Microphone,
    Note,
    ServerMessage,
    Speech,
    SpokenControl,
    Voice,
    client_message,
)
from interviewer.regenerate import Regeneration, RegenerationRequest, Regenerator
from interviewer.results import (
    NoResult,
    ReportView,
    interview_folder,
    interview_names,
    read_report,
    read_transcript,
    saved_state,
)
from interviewer.settings_edit import (
    SettingRefused,
    SettingsEdit,
    SettingsView,
    read_settings,
    save_settings,
)
from interviewer.tree import TreeError
from interviewer.tree_edit import (
    EditRefused,
    NoTree,
    TreeEdit,
    TreeView,
    read_request,
    read_tree,
    save_edit,
    tree_names,
)
from interviewer.voice import Speak, Speaking, load_voice

HOST = "127.0.0.1"
STATIC = Path(__file__).parent / "static"
# How long Ctrl+C waits for connections to close.
STOP_SECONDS = 2


class ServerError(Exception):
    """The server cannot start. The message is written for the user."""


def create_app(
    settings: Settings, models: ModelConfig, new_client: Callable[[], ModelClient]
) -> FastAPI:
    """``new_client`` gives a client for one run, as the usage caps per run count it."""
    # Windows takes these from the registry, where another program may have changed them. The
    # browser runs no script that is served as another type.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    regenerator = Regenerator(settings, models, new_client)
    pipeline = Pipeline(settings, models, new_client)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await asyncio.gather(regenerator.stop(), pipeline.stop())

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    # A web site can point its own name at 127.0.0.1, but the browser still sends that name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.middleware("http")(_only_the_page_changes_things)
    app.middleware("http")(_always_check_for_a_new_version)
    for error, status in (
        (NoTree, 404),
        (NoResult, 404),
        (EditRefused, 422),
        (SettingRefused, 422),
        (TreeError, 409),
        (ContentError, 409),
        (ConfigError, 409),
        (InterviewError, 409),
    ):
        app.add_exception_handler(error, partial(_explain, status))
    _add_tree_api(app, settings.content_dir, regenerator)
    _add_settings_api(app, settings)
    _add_results_api(app, settings.interviews_dir, pipeline)
    new_controller = partial(Controller, settings, models, new_client, pipeline.start)
    voice = Once(lambda: load_voice(settings.voice_models_dir))
    app.add_api_websocket_route("/ws", partial(_talk, new_controller, SpeechModels(), voice))
    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def _add_tree_api(app: FastAPI, content_dir: Path, regenerator: Regenerator) -> None:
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

    # Async: what they start and look at runs in the server's event loop.
    @app.post("/api/trees/{name}/regeneration", status_code=202)
    async def regenerate(
        name: str, wanted: Annotated[RegenerationRequest, Depends(_regeneration)]
    ) -> Regeneration:
        return await regenerator.start(name, wanted)

    @app.get("/api/trees/{name}/regeneration")
    async def regeneration(name: str) -> Regeneration | None:
        return regenerator.latest(name)


def _add_settings_api(app: FastAPI, in_use: Settings) -> None:
    # Not async: they read and write files.
    @app.get("/api/settings")
    def read() -> SettingsView:
        return read_settings(in_use)

    @app.patch("/api/settings")
    def save(edit: Annotated[SettingsEdit, Depends(_settings_edit)]) -> SettingsView:
        return save_settings(in_use, edit)


def _add_results_api(app: FastAPI, interviews_dir: Path, pipeline: Pipeline) -> None:
    # Not async: they read files.
    @app.get("/api/interviews")
    def names() -> list[str]:
        return interview_names(interviews_dir)

    @app.get("/api/interviews/{name}/report")
    def read(name: str) -> ReportView:
        return read_report(
            interviews_dir,
            name,
            pipeline.step(name),
            pipeline.error(name),
            pipeline.refusal(name),
        )

    # Async: what it starts runs in the server's event loop.
    @app.post("/api/interviews/{name}/grading", status_code=202)
    async def grade(name: str) -> None:
        folder = await asyncio.to_thread(interview_folder, interviews_dir, name)
        if await asyncio.to_thread(saved_state, folder) == "not over":
            raise InterviewError(f"The interview {name} is not over, so it cannot be graded yet")
        pipeline.start(folder, automatic=False)

    @app.get("/api/interviews/{name}/transcript")
    def transcript(name: str) -> Response:
        # It has only text and a style of its own, so nothing else in it may do anything.
        policy = "default-src 'none'; style-src 'unsafe-inline'"
        page = read_transcript(interviews_dir, name)
        return HTMLResponse(page, headers={"Content-Security-Policy": policy})


async def _settings_edit(request: Request) -> SettingsEdit:
    return read_request(SettingsEdit, "a change of the settings", await request.body())


async def _edit(request: Request) -> TreeEdit:
    return read_request(TreeEdit, "a topic tree", await request.body())


async def _regeneration(request: Request) -> RegenerationRequest:
    return read_request(RegenerationRequest, "a topic to write again", await request.body())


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


async def _talk(
    new_controller: Callable[[Callable[[ServerMessage], Awaitable[None]]], Controller],
    speech_models: SpeechModels,
    voice: Once[Speak],
    websocket: WebSocket,
) -> None:
    if not _from_the_page(websocket):
        log_event(logging.WARNING, "ws.refused", reason="not from the app's own page")
        await websocket.close()  # before it is accepted: the other side gets "403 Forbidden"
        return
    start = time.perf_counter()
    await websocket.accept()
    log_event(logging.INFO, "ws.connect")
    send = partial(_send, websocket)
    speaking = Speaking(voice, send)

    async def say(message: ServerMessage) -> None:
        await send(message)
        await speaking.follow(message)

    controller = new_controller(say)
    microphone = Listening(speech_models, controller.key_terms, send)

    async def interview() -> None:
        await send(Hello(version=__version__))
        await controller.run()

    interviewing = asyncio.create_task(interview())
    reading = asyncio.create_task(_read_all(websocket, controller, microphone, speaking, send))
    listening = asyncio.create_task(microphone.run())
    voicing = asyncio.create_task(speaking.run())
    tasks = (interviewing, reading, listening, voicing)
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        reading.cancel()
        listening.cancel()
        voicing.cancel()
        controller.close()  # which ends ``interviewing``
        try:
            await asyncio.wait(tasks)
        finally:  # also when the app stops meanwhile
            seconds = round(time.perf_counter() - start, 3)
            log_event(logging.INFO, "ws.disconnect", seconds=seconds)
    for task in tasks:
        error = None if task.cancelled() else task.exception()
        if error and not isinstance(error, WebSocketDisconnect):
            raise error


async def _read_all(
    websocket: WebSocket,
    controller: Controller,
    microphone: Listening,
    speaking: Speaking,
    send: Callable[[ServerMessage], Awaitable[None]],
) -> None:
    """Read all the time: else a page that is closed is only noticed when something is sent."""
    while True:
        data = await _receive(websocket)
        try:
            message = client_message.validate_json(data)
        except ValidationError as error:
            # Without the message itself, which can hold what the user said.
            log_event(logging.WARNING, "ws.message.refused", problems=error.error_count())
            await send(Error(message="The app did not understand a message from its page."))
            continue
        if isinstance(message, Microphone | Audio | Hold | EndTurn | Speech):
            microphone.take(message)
            if isinstance(message, Speech) and not message.on and speaking.all_sent:
                controller.heard_all()
        elif isinstance(message, Voice):
            await speaking.switch(message.on)
        elif isinstance(message, BargeIn):
            await _barge_in(message, controller, microphone, speaking)
        elif isinstance(message, SpokenControl):
            await _control(message, controller, speaking, send)
        else:
            if isinstance(message, Finish):
                await speaking.stop()
            await controller.take(message)


async def _control(
    message: SpokenControl,
    controller: Controller,
    speaking: Speaking,
    send: Callable[[ServerMessage], Awaitable[None]],
) -> None:
    """The page does the rest, see ``SpokenControl``."""
    log_event(logging.INFO, "control.spoken", control=message.control)
    if message.control == "wait":
        controller.wait(message.question)
    if message.control != "repeat":
        return
    text = controller.repeat(message.question, aloud=speaking.on)
    if text and speaking.on:
        await speaking.repeat(text)
    elif text:
        why = "The voice is off, so the question is only on the page."
        await send(Note(message=f"{why} Tick Speak the questions aloud to hear it."))


async def _barge_in(
    message: BargeIn, controller: Controller, microphone: Listening, speaking: Speaking
) -> None:
    """The page is silent already. Now the voice and Claude are stopped too."""
    since = microphone.since_barge_in() if message.by == "speech" else None
    if since is None:  # the page noticed it, also if the user spoke before the voice did
        log_barge_in(message.by)
    spoken = await speaking.barge_in(message.played)
    stops_claude = spoken is not None and controller.barge_in(spoken)
    log_event(
        logging.INFO,
        "bargein.silent",
        seconds=round((since or 0) + message.delay, 3),
        spoken_chars=spoken,
        stops_claude=stops_claude,
    )


async def _receive(websocket: WebSocket) -> str | bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message["code"])
    data: str | bytes = message.get("text") or message.get("bytes") or ""
    return data


async def _send(websocket: WebSocket, message: ServerMessage) -> None:
    await websocket.send_text(message.model_dump_json())


class _PageConnection(WebSocketsSansIOProtocol):
    def shutdown(self) -> None:
        """The app stops. uvicorn 0.58 raises an error here if the page is being closed just then.

        That would skip the rest of what the app does at its end.
        """
        if self.transport.is_closing():
            self.stop_keepalive()
        else:
            super().shutdown()


def new_server(app: FastAPI) -> uvicorn.Server:
    config = uvicorn.Config(
        app,
        ws=_PageConnection,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=STOP_SECONDS,
    )
    return uvicorn.Server(config)


def serve(settings: Settings, models: ModelConfig, new_client: Callable[[], ModelClient]) -> None:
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
        try:
            new_server(create_app(settings, models, new_client)).run(sockets=[listener])
        except KeyboardInterrupt:  # Ctrl+C, after the server has ended properly
            print("The app has stopped.")
            raise
