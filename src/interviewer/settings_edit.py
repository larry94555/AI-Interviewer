"""Reading and changing the settings of ``interviewer.toml`` (UI-4), for the app's page."""

import logging
import threading
import time
from dataclasses import asdict
from pathlib import Path

import tomlkit
from pydantic import BaseModel, ConfigDict

from interviewer.config import (
    CONFIG_FILE_NAME,
    SETTINGS,
    ConfigError,
    LoadedConfig,
    Settings,
    load_config,
    parse_config,
    read_config_file,
)
from interviewer.logs import check_log_file, log_event
from interviewer.summaries import save

_one_at_a_time = threading.Lock()  # else one of two changes at the same time could be lost


class SettingRefused(ConfigError):
    """A setting cannot be changed to this. The message says why, for the user to correct it."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class SettingsEdit(_Model):
    changes: dict[str, int | str]  # by the name of the setting, only those that are changed


class SettingView(_Model):
    name: str
    meaning: str
    value: int | str
    default: int | str
    source: str  # "default", the settings file or an environment variable
    fixed: bool  # by an environment variable, so that a change in the file would do nothing
    choices: tuple[str, ...]
    limits: tuple[int, int] | None


class SettingsView(_Model):
    file: str  # where a change is saved, also if there is no such file yet
    settings: list[SettingView]
    waiting: list[str]  # the settings that the running app takes over only at its next start


def read_settings(in_use: Settings) -> SettingsView:
    """The settings as they are now. ``in_use``: those that the running app started with."""
    return _view(load_config(), in_use)


def save_settings(in_use: Settings, edit: SettingsEdit) -> SettingsView:
    """Write the changes to the settings file. All else in it stays, also the user's comments."""
    start = time.perf_counter()
    with _one_at_a_time:
        # All that follows is about this text, also if another program changes the file meanwhile.
        before = read_config_file()
        config = parse_config(*before)
        file = _file(config)
        try:
            for name, value in edit.changes.items():
                _check(config, name, value)
            if "data_dir" in edit.changes:
                # Else the app could not start again, and this page could not put it right.
                folder: Path = SETTINGS["data_dir"].check(edit.changes["data_dir"])
                check_log_file(Settings(folder, "", ""))
        except ConfigError as error:
            log_event(logging.WARNING, "config.refused", settings=list(edit.changes))
            raise SettingRefused(f"The change is not saved: {error}") from error
        document = tomlkit.parse(before[1])
        for name, value in edit.changes.items():
            document[name] = _written(value)
        text = document.as_string()
        changed = parse_config(file, text)
        if read_config_file() != before:
            log_event(logging.WARNING, "config.conflict", file=file)
            raise ConfigError(
                f"{file} was changed by another program just now, so the change is not saved. "
                "Save again to make it in the new file"
            )
        try:
            # Not in place of a link, but where it leads to.
            save(text.removesuffix("\n"), file.resolve())
        except OSError as error:
            log_event(logging.ERROR, "config.save_failed", file=file, error=error.strerror)
            raise ConfigError(f"cannot write {file}: {error.strerror}") from error
    seconds = round(time.perf_counter() - start, 3)
    log_event(logging.INFO, "config.saved", file=file, settings=list(edit.changes), seconds=seconds)
    return _view(changed, in_use)


def _view(config: LoadedConfig, in_use: Settings) -> SettingsView:
    now = asdict(config.settings)
    return SettingsView(
        file=str(_file(config)),
        settings=[
            SettingView(
                name=name,
                meaning=setting.meaning,
                value=now[name] if setting.limits else str(now[name]),
                default=setting.default,
                source=config.sources[name],
                fixed=_fixed(config, name),
                choices=setting.choices,
                limits=setting.limits,
            )
            for name, setting in SETTINGS.items()
        ],
        waiting=[
            name
            for name, value in asdict(in_use).items()
            if SETTINGS[name].at_start and value != now[name]
        ],
    )


def _file(config: LoadedConfig) -> Path:
    return config.config_file or Path.cwd() / CONFIG_FILE_NAME


def _fixed(config: LoadedConfig, name: str) -> bool:
    return config.sources[name] not in ("default", str(config.config_file))


def _check(config: LoadedConfig, name: str, value: int | str) -> None:
    if name not in SETTINGS:
        raise ConfigError(f"there is no setting {name}")
    if _fixed(config, name):
        raise ConfigError(
            f"{name} is set by the environment variable {config.sources[name]}, which wins over "
            "the file"
        )
    try:
        SETTINGS[name].check(value)
    except ValueError as error:
        raise ConfigError(f"{name} {error}, not {value!r}") from error


def _written(value: int | str) -> object:
    """In single quotes where that can be, so that Windows paths look like themselves."""
    if isinstance(value, str) and value.isprintable() and "'" not in value:
        return tomlkit.string(value, literal=True)
    return value
