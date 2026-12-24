"""Which Claude model each role uses, and the gate that every use of a model goes through."""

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

# Every role, with the cheapest model that should do its job.
DEFAULT_MODELS = {
    "interviewer": HAIKU,  # asks the questions and gives the provisional grades, in one call
    "chunk_summarizer": HAIKU,
    "tier1_answerer": HAIKU,
    "topic_modeler": SONNET,
    "grader": SONNET,  # final grading
}


def _is_fable(model: str) -> bool:
    """Larry's rule (2026-12-14): never Fable, whatever the allowed list says."""
    return "fable" in model.lower()


@dataclass(frozen=True)
class ModelConfig:
    models: dict[str, str]  # role -> model
    sources: dict[str, str]  # role -> where its model came from
    allowed: tuple[str, ...]
    models_file: Path | None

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


def load_model_config(folder: Path) -> ModelConfig:
    """Read ``models.toml`` in the folder, if there is one, and put every role through the gate."""
    path = folder / MODELS_FILE_NAME
    models_file = path if path.exists() else None
    models = dict(DEFAULT_MODELS)
    sources = dict.fromkeys(models, "default")
    allowed: tuple[str, ...] = DEFAULT_ALLOWED
    if models_file:
        data = read_toml(models_file)
        if "allowed_models" in data:
            allowed = _check_allowed(models_file, data.pop("allowed_models"))
        for role, model in _check_roles(models_file, data).items():
            models[role] = model
            sources[role] = _source(models_file, role)
    config = ModelConfig(models, sources, allowed, models_file)
    for role in models:
        config.model_for(role)
    log_event(
        logging.INFO,
        "model.config.loaded",
        models_file=models_file,
        models=models,
        allowed=allowed,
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
