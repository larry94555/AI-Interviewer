"""The versions of the Accuracy Score's priors that come with the app (SCORE-10)."""

from collections.abc import Mapping

from interviewer.estimate import GradePrior
from interviewer.versions import saved_versions

# The priors of each level of the tree. A level that is left out has the uniform one.
LevelPriors = Mapping[int, GradePrior]

UNIFORM = "uniform"


def load_versions() -> dict[str, LevelPriors]:
    """Every version that comes with the app, from old to new: uniform, v1, v2 and so on."""
    versions: dict[str, LevelPriors] = {UNIFORM: {}}
    for name, saved in saved_versions("priors"):
        versions[name] = {
            int(level): GradePrior(**prior) for level, prior in saved["levels"].items()
        }
    return versions
