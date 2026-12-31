"""Asking Claude for an answer that keeps the app's rules, and again if it does not."""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from interviewer.model import ModelSession, Reply, UnusableAnswer
from interviewer.tree import explain

ATTEMPTS = 3  # the first one included


class Unusable(Exception):
    """An answer breaks the rules. The message tells Claude which."""


async def ask_usable[Answer: BaseModel, Result](
    session: ModelSession,
    prompt: str,
    form: type[Answer],
    read: Callable[[Answer], Result],
    what: str,
    retry: Callable[[int], object],
    replied: Callable[[Reply], object] = lambda _: None,
) -> tuple[Answer, Result]:
    """The answer, and what ``read`` makes of it. If it is unusable, Claude is told why and asked
    again in the same session.

    ``read`` raises ``Unusable``. ``what`` Claude gives, for the message if no attempt is usable.
    ``retry`` is told the number of each attempt that another one follows, and ``replied`` gets
    every reply, also an unusable one, and one without data for a call that ended with an
    ``UnusableAnswer``. Any other error is not caught.
    """
    problem = ""
    for attempt in range(1, ATTEMPTS + 1):
        data: Any = None
        try:
            async for item in session.send(prompt):
                if isinstance(item, Reply):
                    data = item.data
                    replied(item)
            answer = form.model_validate(data)
            return answer, read(answer)
        except UnusableAnswer as error:
            replied(Reply(lookups=error.lookups, usage=error.usage))
            problem = f"\n  {error}"
        except ValidationError as error:
            problem = explain(error)
        except Unusable as error:
            problem = str(error)
        if attempt < ATTEMPTS:
            retry(attempt)
            prompt = f"That answer cannot be used:{problem}\nGive all of it again, corrected."
    raise UnusableAnswer(
        f"Claude gave no usable {what} in {ATTEMPTS} attempts. The last one:{problem}"
    )
