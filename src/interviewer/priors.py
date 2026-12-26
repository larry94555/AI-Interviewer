"""The versions of the Accuracy Score's priors that come with the app (SCORE-10)."""

import json
from collections.abc import Mapping
from importlib.resources import files

from interviewer.estimate import GradePrior

# The priors of each level of the tree. A level that is left out has the uniform one.
LevelPriors = Mapping[int, GradePrior]

UNIFORM = "uniform"


def load_versions() -> dict[str, LevelPriors]:
    """Every version that comes with the app, from old to new: uniform, v1, v2 and so on."""
    versions: dict[str, LevelPriors] = {UNIFORM: {}}
    folder = files("interviewer") / "accuracy_priors"
    while (file := folder / f"accuracy_priors_v{len(versions)}.json").is_file():
        levels = json.loads(file.read_text(encoding="utf-8"))["levels"]
        versions[f"v{len(versions)}"] = {
            int(level): GradePrior(**prior) for level, prior in levels.items()
        }
    return versions
