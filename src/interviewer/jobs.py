"""Work that runs side by side, such as several Claude sessions."""

import asyncio
from collections.abc import Callable, Coroutine, Iterable
from typing import Any

from interviewer.model import ModelError
from interviewer.usage import CapReached


async def together(jobs: list[Coroutine[Any, Any, None]]) -> None:
    """Run side by side. When one fails, the others have stopped before its error is raised."""
    tasks = [asyncio.create_task(job) for job in jobs]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def work_through(
    jobs: Iterable[Callable[[], Coroutine[Any, Any, None]]], side_by_side: int
) -> None:
    """Run the jobs in their order, a few at a time.

    When Claude fails one, or a cap stops it, no new ones start, but those that run are finished
    before the error is raised: their calls were paid for.
    """
    waiting = iter(jobs)
    failed: list[CapReached | ModelError] = []

    async def worker() -> None:
        for job in waiting:
            try:
                await job()
            except (CapReached, ModelError) as error:
                failed.append(error)
            if failed:
                return

    await together([worker() for _ in range(side_by_side)])
    if failed:
        raise failed[0]
