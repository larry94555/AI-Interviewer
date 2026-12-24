"""Which Claude model each role uses, and the gate that every use of a model goes through."""

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from interviewer.config import ConfigError, read_toml
from interviewer.logs import log_event

MODELS_FILE_NAME = "models.toml"

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"
OPUS = "claude-opus-5-5"

# Larry's rule (2026-12-14): nothing stronger than Opus 5.5, and never Fable.
ALLOWED_MODELS = (HAIKU, SONNET, OPUS)

# Every role, with the cheapest model that should do its job.
DEFAULT_MODELS = {
    "interviewer": HAIKU,  # asks the questions and gives the provisional grades, in one call
    "chunk_summarizer": HAIKU,
    "tier1_answerer": HAIKU,
    "topic_modeler": SONNET,
    "grader": SONNET,  # final grading
}


@dataclass(frozen=True)
class ModelConfig:
    models: dict[str, str]  # role -> model
    sources: dict[str, str]  # role -> where its model came from
    models_file: Path | None

    def model_for(self, role: str) -> str:
        """The gate: the only way to get a model to call. Refuses one that is not allowed."""
        model = self.models[role]
        if model not in ALLOWED_MODELS:
            source = self.sources[role]
            log_event(logging.ERROR, "model.gate.refused", role=role, model=model, source=source)
            raise ConfigError(
                f"{role} (from {source}) may not use the model {model!r}. Allowed: "
                f"{', '.join(ALLOWED_MODELS)}. Nothing above Opus 5.5, and never Fable."
            )
        return model


def load_model_config(folder: Path) -> ModelConfig:
    """Read ``models.toml`` in the folder, if there is one, and put every role through the gate."""
    path = folder / MODELS_FILE_NAME
    models_file = path if path.exists() else None
    models = dict(DEFAULT_MODELS)
    sources = dict.fromkeys(models, "default")
    if models_file:
        for role, model in _read_roles(models_file).items():
            models[role] = model
            sources[role] = _source(models_file, role)
    config = ModelConfig(models, sources, models_file)
    for role in models:
        config.model_for(role)
    log_event(logging.INFO, "model.config.loaded", models_file=models_file, models=models)
    return config


def _read_roles(path: Path) -> dict[str, str]:
    data = read_toml(path)
    roles = data.pop("models", {})
    if data:
        raise ConfigError(f"unknown entry {next(iter(data))} in {path}. Put roles under [models].")
    if not isinstance(roles, dict):
        raise ConfigError(f"models in {path} must be a [models] table")
    for role, model in roles.items():
        if role not in DEFAULT_MODELS:
            raise ConfigError(
                f"unknown role {role} in {path}. Known roles: {', '.join(DEFAULT_MODELS)}"
            )
        if not isinstance(model, str):
            raise ConfigError(f"{role} (from {_source(path, role)}) must be a model name in quotes")
    return roles


def _source(path: Path, role: str) -> str:
    """The file and, when the role is on a line of its own, the line: tomllib does not give it."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for number, line in enumerate(lines, start=1):
        if re.match(rf"""\s*["']?{role}["']?\s*=""", line):
            return f"{path} line {number}"
    return str(path)
