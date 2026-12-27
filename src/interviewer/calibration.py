"""The calibrations of the Accuracy Score that come with the app (ACC-5).

A calibration corrects the chance worked out for a topic (P_t) to how often such chances turned
out right in simulated interviews.
"""

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from interviewer.versions import saved_versions

NOT_CALIBRATED = "none"

# The scoring rule of the versions that do not name theirs: they are from before it had a name.
UNNAMED_RULE = "skipped-is-left-out"


@dataclass(frozen=True)
class Step:
    """Chances from ``start`` up to the start of the next step are all corrected to ``chance``."""

    start: float
    chance: float


@dataclass(frozen=True)
class Calibration:
    """The steps, and the settings of the chances they correct. Those of others they would not."""

    rule: str
    method: str
    priors: str
    delta: float
    steps: tuple[Step, ...]  # both numbers rise from step to step, and the first starts at 0


def corrected(chance: float, steps: Sequence[Step]) -> float:
    return steps[bisect_right(steps, chance, key=lambda step: step.start) - 1].chance


def load_calibrations() -> dict[str, Calibration]:
    """Every version that comes with the app, from old to new."""
    versions = {}
    for name, saved in saved_versions("calibration"):
        snapshot = saved["source"]["snapshot"]
        versions[name] = Calibration(
            rule=snapshot.get("rule", UNNAMED_RULE),
            method=snapshot["method"],
            priors=snapshot["priors"],
            delta=snapshot["delta"],
            steps=tuple(Step(**step) for step in saved["steps"]),
        )
    return versions
