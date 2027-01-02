"""Settings: defaults, then ``interviewer.toml``, then ``INTERVIEWER_*`` environment variables."""

import os
import tomllib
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
    # Of an interview. ``accuracy_margin`` is the delta of the Accuracy Score.
    language: str = "ENGLISH"
    interview_minutes: int = 30
    target_accuracy: int = 90
    accuracy_margin: int = 10
    turn_pause_ms: int = 2500  # of a spoken answer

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
    def interviews_dir(self) -> Path:
        return self.data_dir / "interviews"

    @property
    def voice_models_dir(self) -> Path:
        return self.data_dir / "voice" / "models"  # where the voice spike has them too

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


@dataclass(frozen=True)
class Setting:
    """What a setting is for, and what it may be: a folder, a word from a list or a number."""

    meaning: str  # for the user, on the settings page
    default: str | int
    choices: tuple[str, ...] = ()
    limits: tuple[int, int] | None = None  # the fewest and the most, for a number
    # False: each interview reads it when it starts, so the running app needs no restart.
    at_start: bool = True

    def check(self, value: object) -> Any:
        """The value as the app uses it. Raises ``ValueError`` with what it must be."""
        if self.limits:
            return _whole_number(value, *self.limits)
        return _choice(value, self.choices) if self.choices else _folder(value)


def _choice(value: object, choices: tuple[str, ...]) -> str:
    if isinstance(value, str) and value.upper() in choices:
        return value.upper()
    raise ValueError(f"must be one of {', '.join(choices)}")


def _whole_number(value: object, fewest: int, most: int) -> int:
    if isinstance(value, str) and value.isdecimal():  # from the environment
        value = int(value)
    if type(value) is int and fewest <= value <= most:  # not a bool, which is an int too
        return value
    raise ValueError(f"must be a whole number from {fewest} to {most}")


# Every setting, in the order in which they are shown.
SETTINGS = {
    "data_dir": Setting(
        "Folder for everything the app saves. A full path, or one starting with ~ (your user "
        "folder). What is saved already stays in the old folder: move it yourself.",
        "~/ai-interviewer-data",
    ),
    "console_log_level": Setting(
        "Least serious log lines shown on the console.", "WARNING", choices=LOG_LEVELS
    ),
    "file_log_level": Setting(
        "Least serious log lines written to the log file.", "INFO", choices=LOG_LEVELS
    ),
    "max_topics": Setting(
        "The most topics that a topic tree may get. The scores were tested on trees of up to 60.",
        Settings.max_topics,
        limits=(3, 500),
    ),
    "max_levels": Setting(
        "The most levels of topics and subtopics that a topic tree may get.",
        Settings.max_levels,
        limits=(1, 4),  # more have no default shares
    ),
    "max_summary_chars": Setting(
        "How many characters of summaries Claude may get at once to plan the topics. 400000 is "
        "about 100,000 tokens. Content with more is refused. With a much higher value the model "
        "may not be able to take it all in.",
        Settings.max_summary_chars,
        limits=(10_000, 10_000_000),
    ),
    "port": Setting(
        "The port of this page. After a change the page is at a new address, which "
        "opens when you start the app again.",
        Settings.port,
        limits=(1024, 65535),  # lower ones belong to the system
    ),
    "language": Setting(
        "The language of an interview. Only English so far.",
        Settings.language,
        choices=("ENGLISH",),
        at_start=False,
    ),
    "interview_minutes": Setting(
        "How long an interview takes, in minutes. When the time is up, no new question comes, and "
        "you have 2 minutes to send your last answer. It ends earlier only when every topic that "
        "it can still reach is covered to target_accuracy.",
        Settings.interview_minutes,
        limits=(1, 240),
        at_start=False,
    ),
    "target_accuracy": Setting(
        "How sure, in percent, an interview wants to be of a topic before it leaves it. Lower it "
        "if interviews reach too few topics in their time.",
        Settings.target_accuracy,
        limits=(1, 100),
        at_start=False,
    ),
    "accuracy_margin": Setting(
        "How many points, up or down, the score of a topic may be off and still count as right "
        "for the Accuracy Score. The Accuracy Score was tested and corrected for 10 only.",
        Settings.accuracy_margin,
        limits=(1, 50),
        at_start=False,
    ),
    "turn_pause_ms": Setting(
        "How long you can be silent before a spoken answer counts as finished, in milliseconds. "
        "Raise it if you are cut off while you think; lower it for faster replies. A change "
        "counts from the next time you turn on the microphone, also during an interview.",
        Settings.turn_pause_ms,
        limits=(300, 20_000),
        at_start=False,
    ),
}


def load_config() -> LoadedConfig:
    """Read and validate the settings; raise ``ConfigError`` naming whatever is wrong."""
    return parse_config(*read_config_file())


def read_config_file() -> tuple[Path | None, str]:
    """The settings file with its text, or None if there is no such file."""
    config_file = _find_config_file()
    return config_file, _read_text(config_file) if config_file else ""


def parse_config(config_file: Path | None, text: str) -> LoadedConfig:
    """The settings in effect with this text in the file."""
    # name -> (value, source); later sources replace earlier ones.
    raw: dict[str, tuple[object, str]] = {
        name: (setting.default, "default") for name, setting in SETTINGS.items()
    }
    if config_file:
        hint = " Put Windows paths in single quotes."
        for name, value in _parse_toml(config_file, text, hint).items():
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
            values[name] = SETTINGS[name].check(value)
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


def read_toml(path: Path) -> dict[str, Any]:
    return _parse_toml(path, _read_text(path))


def _read_text(path: Path) -> str:
    try:
        # utf-8-sig: Windows PowerShell 5.1 writes a byte order mark, which tomllib refuses.
        return path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ConfigError(f"{path} is not saved as UTF-8 text") from error


def _parse_toml(path: Path, text: str, hint: str = "") -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}.{hint}") from error


def _check_known(name: str, shown_as: str, where: str) -> None:
    if name not in SETTINGS:
        raise ConfigError(
            f"unknown setting {shown_as} in {where}. Known settings: {', '.join(SETTINGS)}"
        )
