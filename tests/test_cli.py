import json
import subprocess
import sys
from pathlib import Path

import pytest
from fake_model import FakeModelClient

from interviewer import __version__
from interviewer.accuracy import DEFAULT_SNAPSHOT, LATEST_PRIORS
from interviewer.cli import _show_bands, main
from interviewer.config import load_config
from interviewer.harness_report import tier1_part, write_tier1
from interviewer.metrics import ALL_PROFILES, Band, Metrics
from interviewer.model_config import load_model_config
from interviewer.simulate import PROFILES
from interviewer.usage import CappedModelClient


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
    assert "Settings file: none found\n" in output.out
    assert f"Log file: {log_file}" in output.out
    assert f"data_dir = {tmp_path / 'ai-interviewer-data'}  (default)" in output.out
    assert "console_log_level = INFO  (INTERVIEWER_CONSOLE_LOG_LEVEL)" in output.out
    assert f"INFO app.start version={__version__}" in output.err

    start, loaded, priors, calibration, models = [
        json.loads(line) for line in log_file.read_text("utf-8").splitlines()
    ]
    assert (start["event"], start["version"]) == ("app.start", __version__)
    assert (loaded["event"], loaded["file_log_level"]) == ("config.loaded", "INFO")
    assert (priors["event"], priors["latest"]) == ("priors.loaded", LATEST_PRIORS)
    assert (calibration["event"], calibration["latest"]) == (
        "calibration.loaded",
        DEFAULT_SNAPSHOT.calibration,
    )
    assert (models["event"], models["models"]["grader"]) == (
        "model.config.loaded",
        "claude-sonnet-5-6",
    )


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


def test_config_models_prints_each_roles_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "interviewer.toml").touch()
    (folder / "models.toml").write_text("[models]\ngrader = 'claude-opus-5-6'\n", "utf-8")
    monkeypatch.setenv("INTERVIEWER_CONFIG", str(folder / "interviewer.toml"))
    assert main(["config", "models"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"Models file: {folder / 'models.toml'}",
        "Allowed models: claude-haiku-5-5, claude-sonnet-5-5, claude-sonnet-5-6, "
        "claude-opus-5-5, claude-opus-5-6",
        "interviewer = claude-haiku-5-5  (default)",
        "chunk_summarizer = claude-haiku-5-5  (default)",
        "tier1_answerer = claude-haiku-5-5  (default)",
        "topic_modeler = claude-sonnet-5-6  (default)",
        f"grader = claude-opus-5-6  ({folder / 'models.toml'} line 2)",
        "Usage caps: none",
        "Claude calls today: 0",
    ]


def test_config_models_prints_the_caps_and_todays_calls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    caps = "[caps.run]\nclaude-opus-5-6 = 0\n[caps.day]\nall = 500\n"
    (tmp_path / "models.toml").write_text(caps, "utf-8")
    assert main(["config", "models"]) == 0
    calls_file = load_config().settings.calls_file
    client = CappedModelClient(FakeModelClient({}), load_model_config(tmp_path), calls_file)
    client.count_call("claude-haiku-5-5")
    capsys.readouterr()
    assert main(["config", "models"]) == 0
    assert capsys.readouterr().out.splitlines()[-5:] == [
        "Usage caps: 2",
        "  the cap of 0 per run for claude-opus-5-6",
        "  the cap of 500 per day for all models together",
        "Claude calls today: 1",
        "  claude-haiku-5-5: 1",
    ]


def test_fable_stops_every_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "models.toml").write_text("[models]\ngrader = 'claude-fable-5-2'\n", "utf-8")
    for command in ("show", "models"):
        assert main(["config", command]) == 2
        output = capsys.readouterr()
        assert output.out == ""
        assert "models.toml line 2) may not use the model 'claude-fable-5-2'" in output.err
    log_file = tmp_path / "ai-interviewer-data" / "logs" / "interviewer.log"
    refused = json.loads(log_file.read_text("utf-8").splitlines()[-1])
    assert (refused["event"], refused["role"]) == ("model.gate.refused", "grader")
    assert refused["model"] == "claude-fable-5-2"


def test_the_bands_of_t3_are_judged_only_with_enough_topics(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def show(judge: bool, *bands: Band, profiles: int = 7) -> str:
        group = Metrics("adaptive", ALL_PROFILES, 1, 0, 0, 0, 0, None, bands, 0, (), (), ())
        _show_bands(group, judge, profiles)
        return capsys.readouterr().out

    good, bad, few = Band(100, 75, 80), Band(100, 85, 70), Band(99, 95, 95)
    shown = show(True, good, bad, few)
    assert "Stated 75.0%, observed 80.0%, topics 100: on target\n" in shown
    assert "Stated 85.0%, observed 70.0%, topics 100: missed\n" in shown
    assert "Stated 95.0%, observed 95.0%, topics 99: not judged\n" in shown
    assert shown.endswith("T-3: missed\n")
    assert show(True, good).endswith("T-3: met\n")
    assert show(True, good, few).endswith("T-3: open\n")
    for band, verdict in ((good, "on target"), (bad, "missed")):
        shown = show(True, band, profiles=6)  # enough topics, but not of every profile
        assert f"topics 100: {verdict}\n" in shown
        assert shown.endswith("T-3: open, as only 6 of 7 profiles are covered\n")
    shown = show(False, good, bad)
    assert shown.count("not judged") == 2 and shown.endswith("T-3: open\n")


def test_the_report_judges_t3_only_with_every_profile(tmp_path: Path) -> None:
    file = tmp_path / "report.html"
    bands = (Band(100, 75, 80),)

    def part(*profiles: str) -> str:
        groups = [
            Metrics("adaptive", name, 1, 0, 0, 0, 0, None, bands, 0, bands, bands, ())
            for name in (*profiles, ALL_PROFILES)
        ]
        write_tier1(file, groups, (), 25, "content", "setup")
        return tier1_part(file)

    note = "T-3 is judged once every kind of candidate is covered"
    *most, _ = PROFILES
    assert note in part(*most) and "1 of 1 ✓" not in part(*most)
    assert note not in part(*PROFILES) and "1 of 1 ✓" in part(*PROFILES)
