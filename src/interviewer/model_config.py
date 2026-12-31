"""``models.toml``: the model of each role, the gate every use of a model goes through, the caps."""

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from interviewer.config import ConfigError, read_toml
from interviewer.logs import log_event

MODELS_FILE_NAME = "models.toml"

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-6"

# Used when models.toml has no allowed_models. Larry's limit (2026-12-24): up to Opus 5.6.
DEFAULT_ALLOWED = (HAIKU, "claude-sonnet-5-5", SONNET, "claude-opus-5-5", "claude-opus-5-6")

# A family and a version, such as claude-opus-5-6. A name without a version, such as "opus" or
# "claude-opus-latest", can come to mean a stronger model than the one that was allowed.
_VERSIONED_NAME = re.compile(r"claude-[a-z]+(-[0-9]+)+")

FAMILIES = ("haiku", "sonnet", "opus")  # from the weakest to the strongest

# Every role, with the cheapest model that should do its job.
DEFAULT_MODELS = {
    "interviewer": HAIKU,  # asks the questions and gives the provisional grades, in one call
    "chunk_summarizer": HAIKU,
    "tier1_answerer": HAIKU,
    "topic_modeler": SONNET,
    "grader": SONNET,  # final grading
}

CAP_PERIODS = ("run", "day")
ALL_MODELS = "all"  # in place of a model name: a cap on the calls to every model together


def _is_fable(model: str) -> bool:
    """Larry's rule (2026-12-14): never Fable, whatever the allowed list says."""
    return "fable" in model.lower()


@dataclass(frozen=True)
class Cap:
    """The most Claude calls allowed in a run or a day."""

    period: str  # one of CAP_PERIODS
    model: str  # a model name, or ALL_MODELS
    limit: int

    def __str__(self) -> str:
        models = "all models together" if self.model == ALL_MODELS else self.model
        return f"the cap of {self.limit} per {self.period} for {models}"


@dataclass(frozen=True)
class ModelConfig:
    models: dict[str, str]  # role -> model
    sources: dict[str, str]  # role -> where its model came from
    allowed: tuple[str, ...]
    models_file: Path | None
    caps: tuple[Cap, ...] = ()

    def model_for(self, role: str) -> str:
        """The gate: the only way to get a model to call. Refuses one that is not allowed."""
        model = self.models[role]
        if model not in self.allowed or _is_fable(model):
            source = self.sources[role]
            log_event(logging.ERROR, "model.gate.refused", role=role, model=model, source=source)
            raise ConfigError(
                f"{role} (from {source}) may not use the model {model!r}. Allowed: "
                f"{', '.join(self.allowed)}. The list is allowed_models in {MODELS_FILE_NAME}; "
                "Fable can never be on it."
            )
        return model

    def next_stronger(self, role: str) -> str | None:
        """The allowed model to try if the role's own falls short. None: there is no stronger one.

        That is the newest one of its family, or else the newest one of the next family.
        """
        now = _strength(self.model_for(role))
        newest = {_strength(name)[0]: name for name in sorted(self.allowed, key=_strength)}
        stronger = [name for name in newest.values() if _strength(name) > now]
        return min(stronger, key=_strength) if now[0] >= 0 and stronger else None

    def strongest(self) -> str:
        """The strongest allowed model."""
        return max(self.allowed, key=_strength)


def _strength(model: str) -> tuple[int, tuple[int, ...]]:
    """Its place in FAMILIES, or -1 for another family, and its version without a date."""
    family, *version = model.removeprefix("claude-").split("-")
    place = FAMILIES.index(family) if family in FAMILIES else -1
    return place, tuple(int(number) for number in version if len(number) < 8)


def load_model_config(folder: Path) -> ModelConfig:
    """Read ``models.toml`` in the folder, if there is one, and put every role through the gate."""
    path = folder / MODELS_FILE_NAME
    models_file = path if path.exists() else None
    models = dict(DEFAULT_MODELS)
    sources = dict.fromkeys(models, "default")
    allowed: tuple[str, ...] = DEFAULT_ALLOWED
    caps: tuple[Cap, ...] = ()
    if models_file:
        data = read_toml(models_file)
        if "allowed_models" in data:
            allowed = _check_allowed(models_file, data.pop("allowed_models"))
        caps = _check_caps(models_file, data.pop("caps", {}), allowed)
        for role, model in _check_roles(models_file, data).items():
            models[role] = model
            sources[role] = _source(models_file, role)
    config = ModelConfig(models, sources, allowed, models_file, caps)
    for role in models:
        config.model_for(role)
    log_event(
        logging.INFO,
        "model.config.loaded",
        models_file=models_file,
        models=models,
        allowed=allowed,
        caps=[str(cap) for cap in caps],
    )
    return config


def _check_allowed(path: Path, names: object) -> tuple[str, ...]:
    source = _source(path, "allowed_models")
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(name, str) and _VERSIONED_NAME.fullmatch(name) for name in names)
    ):
        raise ConfigError(
            f"allowed_models (from {source}) must be a list of full model names with a version, "
            f'such as ["{HAIKU}", "{SONNET}"]'
        )
    for name in names:
        if _is_fable(name):
            log_event(logging.ERROR, "model.gate.refused", model=name, source=source)
            raise ConfigError(f"allowed_models (from {source}) may not hold {name!r}: never Fable")
    return tuple(names)


def _check_caps(path: Path, periods: object, allowed: tuple[str, ...]) -> tuple[Cap, ...]:
    if not isinstance(periods, dict):
        raise ConfigError(f"caps in {path} must be the tables [caps.run] and [caps.day]")
    caps = []
    for period, limits in periods.items():
        if period not in CAP_PERIODS or not isinstance(limits, dict):
            raise ConfigError(
                f"wrong entry {period} under caps in {path}. Put caps under [caps.run] or "
                f"[caps.day], such as {ALL_MODELS} = 100"
            )
        for model, limit in limits.items():
            if model != ALL_MODELS and model not in allowed:
                raise ConfigError(
                    f"unknown name {model} under [caps.{period}] in {path}. Use {ALL_MODELS} or "
                    f"an allowed model: {', '.join(allowed)}"
                )
            # type and not isinstance: True and False are ints too.
            if type(limit) is not int or limit < 0:
                raise ConfigError(
                    f"{model} under [caps.{period}] in {path} must be a whole number, 0 or more"
                )
            caps.append(Cap(period, model, limit))
    return tuple(caps)


def _check_roles(path: Path, data: dict[str, Any]) -> dict[str, str]:
    roles = data.pop("models", {})
    if data:
        raise ConfigError(f"unknown entry {next(iter(data))} in {path}. Put roles under [models].")
    if not isinstance(roles, dict):
        raise ConfigError(f"models in {path} must be a [models] table")
    if "allowed_models" in roles:
        raise ConfigError(f"allowed_models in {path} must be above the [models] line")
    for role, model in roles.items():
        if role not in DEFAULT_MODELS:
            raise ConfigError(
                f"unknown role {role} in {path}. Known roles: {', '.join(DEFAULT_MODELS)}"
            )
        if not isinstance(model, str):
            raise ConfigError(f"{role} (from {_source(path, role)}) must be a model name in quotes")
    return roles


def _source(path: Path, name: str) -> str:
    """The file and, when the entry starts a line, the line: tomllib does not give it."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for number, line in enumerate(lines, start=1):
        if re.match(rf"""\s*["']?{name}["']?\s*=""", line):
            return f"{path} line {number}"
    return str(path)
