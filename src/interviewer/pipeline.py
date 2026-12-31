"""What follows an interview by itself (GRADE-7, GATE-S8, STORE-4): final grades, then the scores.

It does what ``interviewer grade`` and ``interviewer gate`` do. All that is done is saved in the
folder of the interview, so ``start`` also goes on with one that failed or was stopped.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from interviewer.config import ConfigError, Settings
from interviewer.gate import GateResult, run_gate
from interviewer.grader import NotRegraded, grade_interview, regrade
from interviewer.ingest import ContentError
from interviewer.interview_store import InterviewError
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelError
from interviewer.model_config import ModelConfig
from interviewer.results import Step, saved_state
from interviewer.tree import TreeError
from interviewer.usage import CapReached


async def grade_and_score(
    client: ModelClient,
    models: ModelConfig,
    settings: Settings,
    folder: Path,
    at: Callable[[Step], None],
) -> GateResult:
    """Do what is not done yet for the interview in this folder. ``at`` hears of each step.

    ``NotRegraded``: rejected grades are not made again, and the provisional scores are saved.
    """
    at("grading")
    await grade_interview(client, models, settings, folder)
    at("scoring")
    result = run_gate(folder)
    if result.only_grades_failed:
        at("regrading")
        if await regrade(client, models, settings, folder, result):
            at("scoring")
            result = run_gate(folder)
    return result


class Pipeline:
    """Runs beside the server, for one interview at a time. The others wait."""

    def __init__(
        self, settings: Settings, models: ModelConfig, new_client: Callable[[], ModelClient]
    ) -> None:
        self._settings = settings
        self._models = models
        self._new_client = new_client
        self._steps: dict[str, Step] = {}  # of those that run or wait, by the name of the folder
        self._errors: dict[str, str] = {}  # why the last try failed, written for the user
        self._refusals: dict[str, str] = {}  # why rejected grades are not made again
        self._tasks: set[asyncio.Task[None]] = set()
        self._one = asyncio.Lock()
        self._stopping = False
        # Of the last job, see ``_in_thread``.
        self._job: tuple[asyncio.AbstractEventLoop, asyncio.Task[None]] | None = None

    def step(self, name: str) -> Step | None:
        """None: nothing is done for this interview now."""
        return self._steps.get(name)

    def error(self, name: str) -> str | None:
        return self._errors.get(name)

    def refusal(self, name: str) -> str | None:
        return self._refusals.get(name)

    def start(self, folder: Path, *, automatic: bool = True) -> None:
        """Do what is not done yet for this interview. To be called in the server's event loop.

        ``automatic``: at the end of the interview, not because the user asked for it.
        """
        name = folder.name
        if self._stopping or name in self._steps:
            return
        self._errors.pop(name, None)
        self._refusals.pop(name, None)
        self._steps[name] = "waiting"
        task = asyncio.create_task(self._run(folder, automatic))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        """For the end of the app: the sessions with Claude are closed. What is done is saved."""
        self._stopping = True
        if self._job:
            loop, task = self._job
            with suppress(RuntimeError):  # the job is over, and its loop closed
                loop.call_soon_threadsafe(task.cancel)
        await asyncio.gather(*self._tasks)

    async def _run(self, folder: Path, automatic: bool) -> None:
        try:
            async with self._one:
                await asyncio.to_thread(self._in_thread, folder, automatic)
        finally:
            del self._steps[folder.name]

    def _in_thread(self, folder: Path, automatic: bool) -> None:
        """With an event loop of its own: the grader waits for locks and writes files in it, which
        would hold up an interview that runs in the server's."""

        async def job() -> None:
            task = asyncio.current_task()
            assert task
            self._job = asyncio.get_running_loop(), task
            if not self._stopping:  # looked at after ``_job`` is set, so that ``stop`` misses none
                await self._grade_and_score(folder, automatic)

        asyncio.run(job())

    async def _grade_and_score(self, folder: Path, automatic: bool) -> None:
        start = time.perf_counter()
        name = folder.name

        def at(step: Step) -> None:
            self._steps[name] = step
            log_event(logging.INFO, "pipeline.step", interview=name, step=step)

        problem = None
        try:
            await grade_and_score(self._new_client(), self._models, self._settings, folder, at)
        except NotRegraded as reason:  # the scores are saved, so this is done
            self._refusals[name] = str(reason)
        except asyncio.CancelledError:  # only ``stop`` does that
            problem = "stopped"
        except (
            CapReached,
            ConfigError,
            ContentError,
            InterviewError,
            ModelError,
            TreeError,
        ) as error:
            problem = type(error).__name__
            self._errors[name] = str(error)
        except Exception as error:  # else the page would not say that it failed
            problem = type(error).__name__
            self._errors[name] = f"Something went wrong in the app ({problem})"
        log_event(
            logging.ERROR if problem else logging.INFO,
            "pipeline.failed" if problem else "pipeline.done",
            interview=name,
            step=self._steps[name],
            state=saved_state(folder),
            automatic=automatic,
            seconds=round(time.perf_counter() - start, 3),
            **({"error": problem} if problem else {}),
        )
