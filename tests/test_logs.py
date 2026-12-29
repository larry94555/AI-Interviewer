import json
import logging
from pathlib import Path

import pytest

from interviewer import logs
from interviewer.config import ConfigError, Settings


def test_file_gets_json_and_console_gets_readable_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(tmp_path, console_log_level="WARNING", file_log_level="INFO")
    logs.setup_logging(settings)
    logs.log_event(logging.DEBUG, "too.quiet")
    logs.log_event(logging.INFO, "file.only", path=tmp_path)
    logs.log_event(logging.WARNING, "both.places", topic="café", count=2)

    entries = [json.loads(line) for line in settings.log_file.read_text("utf-8").splitlines()]
    assert [entry["event"] for entry in entries] == ["file.only", "both.places"]
    assert entries[0]["path"] == str(tmp_path)
    assert entries[1]["level"] == "WARNING"
    assert entries[1]["topic"] == "café"
    assert entries[1]["time"].endswith("+00:00")
    console = capsys.readouterr().err.splitlines()
    assert len(console) == 1
    assert console[0].endswith("WARNING both.places topic=café count=2")


def test_file_rotates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logs, "MAX_FILE_BYTES", 200)
    settings = Settings(tmp_path, console_log_level="ERROR", file_log_level="INFO")
    logs.setup_logging(settings)
    for number in range(20):
        logs.log_event(logging.INFO, "filler", number=number)
    assert len(list(settings.log_file.parent.iterdir())) == 1 + logs.OLD_FILES_KEPT


def test_a_log_file_that_cannot_be_opened_is_explained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[Path] = []

    def refuse(file: Path, **_: object) -> None:
        opened.append(file)
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(logs, "RotatingFileHandler", refuse)
    settings = Settings(tmp_path, console_log_level="ERROR", file_log_level="INFO")
    with pytest.raises(ConfigError, match=r"cannot write .*check data_dir.*Permission denied"):
        logs.setup_logging(settings)
    assert opened == [settings.log_file]  # once
