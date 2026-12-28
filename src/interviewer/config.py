"""Settings: defaults, then ``interviewer.toml``, then ``INTERVIEWER_*`` environment variables."""

import os
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_FILE_NAME = "interviewer.toml"
ENV_PREFIX = "INTERVIEWER_"
CONFIG_FILE_ENV = "INTERVIEWER_CONFIG"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


class ConfigError(Exception):
    """A setting or the settings file is not usable. The message is written for the user."""


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    console_log_level: str
    file_log_level: str
    # What `topics plan` may make, and how much it may give to Claude at once.
    max_topics: int = 60
    max_levels: int = 4
    max_summary_chars: int = 400_000
    # Where `serve` opens the app: http://127.0.0.1:<port>
    port: int = 8760

    @property
    def log_file(self) -> Path:
        return self.data_dir / "logs" / "interviewer.log"

    @property
    def calls_file(self) -> Path:
        return self.data_dir / "model_calls.db"

    @property
    def content_dir(self) -> Path:
        return self.data_dir / "content"

    @property
    def harness_file(self) -> Path:
        return self.data_dir / "harness" / "results.jsonl"

    @property
    def harness_report_file(self) -> Path:
        return self.data_dir / "harness" / "report.html"

    @property
    def harness_priors_file(self) -> Path:
        return self.data_dir / "harness" / "priors.json"

    @property
    def harness_calibration_file(self) -> Path:
        return self.data_dir / "harness" / "calibration.json"


@dataclass(frozen=True)
class LoadedConfig:
    settings: Settings
    sources: dict[str, str]  # setting name -> where its value came from
    config_file: Path | None


def _folder(value: object) -> Path:
    # Windows and Linux both refuse a NUL character in a path, but only once it is used.
    if isinstance(value, str) and "\0" not in value:
        path = Path(os.path.expanduser(value))
        if path.is_absolute():
            return path
    raise ValueError("must be a full folder path, or one starting with ~")


def _log_level(value: object) -> str:
    if isinstance(value, str) and value.upper() in LOG_LEVELS:
        return value.upper()
    raise ValueError(f"must be one of {', '.join(LOG_LEVELS)}")


def _whole_number(fewest: int, most: int) -> Callable[[object], int]:
    def check(value: object) -> int:
        if isinstance(value, str) and value.isdecimal():  # from the environment
            value = int(value)
        if type(value) is int and fewest <= value <= most:  # not a bool, which is an int too
            return value
        raise ValueError(f"must be a whole number from {fewest} to {most}")

    return check


# Every setting: its default and the function that validates it.
_SETTINGS: dict[str, tuple[object, Callable[[object], Any]]] = {
    "data_dir": ("~/ai-interviewer-data", _folder),
    "console_log_level": ("WARNING", _log_level),
    "file_log_level": ("INFO", _log_level),
    "max_topics": (Settings.max_topics, _whole_number(3, 500)),
    "max_levels": (Settings.max_levels, _whole_number(1, 4)),  # more have no default shares
    "max_summary_chars": (Settings.max_summary_chars, _whole_number(10_000, 10_000_000)),
    "port": (Settings.port, _whole_number(1024, 65535)),  # lower ones belong to the system
}


def load_config() -> LoadedConfig:
    """Read and validate the settings; raise ``ConfigError`` naming whatever is wrong."""
    config_file = _find_config_file()
    # name -> (value, source); later sources replace earlier ones.
    raw: dict[str, tuple[object, str]] = {
        name: (default, "default") for name, (default, _) in _SETTINGS.items()
    }
    if config_file:
        hint = " Put Windows paths in single quotes."
        for name, value in read_toml(config_file, hint).items():
            _check_known(name, name, str(config_file))
            raw[name] = (value, str(config_file))
    for variable, value in os.environ.items():
        if variable.startswith(ENV_PREFIX) and variable != CONFIG_FILE_ENV:
            name = variable.removeprefix(ENV_PREFIX).lower()
            _check_known(name, variable, "the environment")
            raw[name] = (value, variable)

    values = {}
    for name, (value, source) in raw.items():
        try:
            values[name] = _SETTINGS[name][1](value)
        except ValueError as error:
            raise ConfigError(f"{name} (from {source}) {error}, not {value!r}") from error
    return LoadedConfig(
        settings=Settings(**values),
        sources={name: source for name, (_, source) in raw.items()},
        config_file=config_file,
    )


def _find_config_file() -> Path | None:
    named = os.environ.get(CONFIG_FILE_ENV)
    if named:
        return Path(named).absolute()
    path = Path.cwd() / CONFIG_FILE_NAME
    return path if path.exists() else None


def read_toml(path: Path, hint: str = "") -> dict[str, Any]:
    try:
        # utf-8-sig: Windows PowerShell 5.1 writes a byte order mark, which tomllib refuses.
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ConfigError(f"{path} is not saved as UTF-8 text") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}.{hint}") from error


def _check_known(name: str, shown_as: str, where: str) -> None:
    if name not in _SETTINGS:
        raise ConfigError(
            f"unknown setting {shown_as} in {where}. Known settings: {', '.join(_SETTINGS)}"
        )
