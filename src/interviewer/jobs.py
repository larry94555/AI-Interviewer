"""Work that runs side by side, such as several Claude sessions."""

import asyncio
from collections.abc import Coroutine
from typing import Any


async def together(jobs: list[Coroutine[Any, Any, None]]) -> None:
    """Run side by side. When one fails, the others have stopped before its error is raised."""
    tasks = [asyncio.create_task(job) for job in jobs]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
