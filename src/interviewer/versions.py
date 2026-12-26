"""The versions of the Accuracy Score's numbers that come with the app, one JSON file each."""

import json
from collections.abc import Iterator
from importlib.resources import files
from typing import Any


def saved_versions(kind: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """The name and content of each version, from old to new: v1, v2 and so on.

    They are the files ``accuracy_<kind>/accuracy_<kind>_v1.json`` and so on.
    """
    folder = files("interviewer") / f"accuracy_{kind}"
    number = 1
    while (file := folder / f"accuracy_{kind}_v{number}.json").is_file():
        yield f"v{number}", json.loads(file.read_text(encoding="utf-8"))
        number += 1
