import json
import subprocess
import sys
from pathlib import Path

import pytest

from interviewer import __version__
from interviewer.cli import main


def test_version_prints_version_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"interviewer {__version__}"


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: interviewer" in capsys.readouterr().out


def test_unknown_argument_exits_with_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--no-such-option"])
    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_python_dash_m_runs_the_cli() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "interviewer", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == f"interviewer {__version__}"


def test_config_show_prints_settings_and_logs_the_start(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INTERVIEWER_CONSOLE_LOG_LEVEL", "INFO")
    assert main(["config", "show"]) == 0
    output = capsys.readouterr()
    log_file = tmp_path / "ai-interviewer-data" / "logs" / "interviewer.log"
    assert "Settings file: none found, using defaults" in output.out
    assert f"Log file: {log_file}" in output.out
    assert f"data_dir = {tmp_path / 'ai-interviewer-data'}  (default)" in output.out
    assert "console_log_level = INFO  (INTERVIEWER_CONSOLE_LOG_LEVEL)" in output.out
    assert f"INFO app.start version={__version__}" in output.err

    start, loaded = [json.loads(line) for line in log_file.read_text("utf-8").splitlines()]
    assert (start["event"], start["version"]) == ("app.start", __version__)
    assert (loaded["event"], loaded["file_log_level"]) == ("config.loaded", "INFO")


def test_bad_setting_stops_the_app(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INTERVIEWER_FILE_LOG_LEVEL", "LOUD")
    assert main(["config", "show"]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "configuration error: file_log_level (from INTERVIEWER_FILE_LOG_LEVEL)" in output.err


def test_unusable_data_folder_stops_the_app(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a_file").touch()
    monkeypatch.setenv("INTERVIEWER_DATA_DIR", str(tmp_path / "a_file"))
    assert main(["config", "show"]) == 2
    assert "cannot write the log file" in capsys.readouterr().err
