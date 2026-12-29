"""Logging: JSON lines in a rotating file, and readable lines on the console (stderr)."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler

from interviewer.config import ConfigError, Settings

MAX_FILE_BYTES = 5_000_000
OLD_FILES_KEPT = 5

_logger = logging.getLogger("interviewer")


def log_event(level: int, event: str, **fields: object) -> None:
    """Log a named event such as ``app.start``. Never pass secrets or personal content."""
    _logger.log(level, event, extra={"fields": fields})


@contextmanager
def only_warnings() -> Iterator[None]:
    """Leave out events below WARNING, for work that repeats thousands of times."""
    level = _logger.level
    _logger.setLevel(logging.WARNING)
    try:
        yield
    finally:
        _logger.setLevel(level)


def setup_logging(settings: Settings) -> None:
    """Send events to the log file and the console, replacing any earlier setup."""
    close_logging()
    file_handler = _open_log_file(settings)
    file_handler.setLevel(settings.file_log_level)
    file_handler.setFormatter(_JsonFormatter())
    console_handler = logging.StreamHandler()
    console_handler.setLevel(settings.console_log_level)
    console_handler.setFormatter(_ConsoleFormatter("%(asctime)s %(levelname)s %(message)s"))
    _logger.setLevel(logging.DEBUG)  # each handler applies its own level
    _logger.addHandler(file_handler)
    _logger.addHandler(console_handler)


def check_log_file(settings: Settings) -> None:
    """Refuse a data folder that the app cannot write in. Makes it if there is none."""
    _open_log_file(settings).close()


def _open_log_file(settings: Settings) -> RotatingFileHandler:
    try:
        settings.log_file.parent.mkdir(parents=True, exist_ok=True)
        return RotatingFileHandler(
            settings.log_file, maxBytes=MAX_FILE_BYTES, backupCount=OLD_FILES_KEPT, encoding="utf-8"
        )
    except OSError as error:
        raise ConfigError(
            f"cannot write the log file {settings.log_file} (check data_dir): {error.strerror}"
        ) from error


def close_logging() -> None:
    for handler in list(_logger.handlers):
        _logger.removeHandler(handler)
        handler.close()


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        return json.dumps(entry, ensure_ascii=False, default=str)


class _ConsoleFormatter(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        fields: dict[str, object] = getattr(record, "fields", {})
        return " ".join([super().formatMessage(record), *(f"{k}={v}" for k, v in fields.items())])
