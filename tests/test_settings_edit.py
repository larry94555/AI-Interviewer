"""Reading and changing the settings the way the app's page does it, over HTTP."""

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest
import tomlkit
from fake_model import fake_app
from fastapi.testclient import TestClient

from interviewer import settings_edit
from interviewer.cli import main
from interviewer.config import SETTINGS, load_config
from interviewer.logs import setup_logging
from interviewer.server import HOST

URL = f"http://{HOST}:8760"
Json = dict[str, Any]


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "interviewer.toml"


def app() -> TestClient:
    """The running app, with the settings that there are now."""
    setup_logging(load_config().settings)
    return TestClient(fake_app(), base_url=URL, headers={"origin": URL})


def by_name(view: Json) -> dict[str, Json]:
    return {setting["name"]: setting for setting in view["settings"]}


def change(page: TestClient, status: int = 200, **changes: object) -> Json:
    response = page.patch("/api/settings", json={"changes": changes})
    assert response.status_code == status, response.text
    answer: Json = response.json()
    return answer


def logged(tmp_path: Path) -> Json:
    log = tmp_path / "ai-interviewer-data" / "logs" / "interviewer.log"
    entry: Json = json.loads(log.read_text("utf-8").splitlines()[-1])
    return entry


def test_every_setting_is_shown_with_its_meaning_default_and_source(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file.write_text("max_topics = 30\nfile_log_level = 'debug'\n", "utf-8")
    monkeypatch.setenv("INTERVIEWER_MAX_LEVELS", "3")
    view = app().get("/api/settings").json()
    assert view["file"] == str(file)
    assert view["waiting"] == []
    settings = by_name(view)
    assert list(settings) == list(SETTINGS) == list(load_config().sources)
    assert all(setting["meaning"] for setting in settings.values())
    assert settings["max_topics"] == {
        "name": "max_topics",
        "meaning": SETTINGS["max_topics"].meaning,
        "value": 30,
        "default": 60,
        "source": str(file),
        "fixed": False,
        "choices": [],
        "limits": [3, 500],
    }
    levels = settings["max_levels"]
    assert (levels["value"], levels["source"]) == (3, "INTERVIEWER_MAX_LEVELS")
    assert levels["fixed"]
    log_level = settings["file_log_level"]
    assert (log_level["value"], log_level["choices"][0]) == ("DEBUG", "DEBUG")
    assert settings["data_dir"]["value"] == str(load_config().settings.data_dir)
    assert (settings["port"]["source"], settings["port"]["fixed"]) == ("default", False)


def test_a_change_makes_the_file_and_the_commands_use_it(
    tmp_path: Path, file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = app()
    view = change(page, max_topics=40)
    assert file.read_text("utf-8") == "max_topics = 40\n"
    assert by_name(view)["max_topics"]["value"] == 40
    assert view["waiting"] == ["max_topics"]  # the running app has the old one
    entry = logged(tmp_path)
    assert (entry["event"], entry["file"]) == ("config.saved", str(file))
    assert entry["settings"] == ["max_topics"]
    assert entry["seconds"] >= 0
    assert app().get("/api/settings").json()["waiting"] == []  # started again
    assert main(["config", "show"]) == 0
    assert f"max_topics = 40  ({file})" in capsys.readouterr().out


def test_an_interview_setting_waits_for_no_restart() -> None:
    view = change(app(), interview_minutes=20, max_topics=40)
    assert view["waiting"] == ["max_topics"]


def test_comments_and_everything_else_in_the_file_stay(tmp_path: Path, file: Path) -> None:
    before = "# Mine\nmax_topics = 30  # for the exam: größer\n\n'port' = 9000\n# The end"
    file.write_text(before, "utf-8-sig")  # as Windows PowerShell 5.1 saves it
    folder = str(tmp_path / "other folder")
    page = app()
    change(page, max_topics=40, data_dir=folder)
    expected = before.replace("30", "40") + f"\ndata_dir = '{folder}'\n"
    assert file.read_text("utf-8") == expected
    change(page, max_topics=30)
    assert file.read_text("utf-8") == expected.replace("40", "30")  # it does not grow
    assert sorted(path.name for path in tmp_path.glob("*.t*")) == ["interviewer.toml"]


def test_a_folder_with_a_quote_in_its_name_can_be_saved(tmp_path: Path, file: Path) -> None:
    folder = str(tmp_path / "it's")
    change(app(), data_dir=folder)
    assert tomllib.loads(file.read_text("utf-8")) == {"data_dir": folder}
    assert load_config().settings.data_dir == Path(folder)


@pytest.mark.parametrize("text", [r"C:\new\one", "tab\there", 'a "quote"', "both ' and \""])
def test_any_text_is_read_again_as_it_was(text: str) -> None:
    written = tomlkit.dumps({"data_dir": settings_edit._written(text)})
    assert tomllib.loads(written) == {"data_dir": text}


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("max_topics", 2, "max_topics must be a whole number from 3 to 500, not 2"),
        ("file_log_level", "LOUD", "file_log_level must be one of DEBUG, "),
        ("data_dir", "relative", "data_dir must be a full folder path"),
        ("data_dri", "x", "there is no setting data_dri"),
        ("max_levels", 2, "set by the environment variable INTERVIEWER_MAX_LEVELS"),
        ("max_topics", True, "This is not a change of the settings"),
        ("max_topics", 30.5, "This is not a change of the settings"),
    ],
)
def test_a_wrong_change_is_refused_with_the_reason(
    file: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: object, reason: str
) -> None:
    monkeypatch.setenv("INTERVIEWER_MAX_LEVELS", "3")
    file.write_text("max_topics = 30\n", "utf-8")
    # Together with a right one, which is not saved either.
    answer = change(app(), 422, port=9000, **{name: value})
    assert reason in answer["error"]
    assert file.read_text("utf-8") == "max_topics = 30\n"


def test_a_data_folder_that_cannot_be_used_is_refused(tmp_path: Path, file: Path) -> None:
    """Else the app could not start again."""
    (tmp_path / "taken").write_text("a file", "utf-8")
    answer = change(app(), 422, data_dir=str(tmp_path / "taken"))
    assert "The change is not saved: cannot write the log file" in answer["error"]
    assert not file.exists()
    assert logged(tmp_path)["event"] == "config.refused"


def test_a_file_that_was_broken_by_hand_is_explained_and_left_alone(file: Path) -> None:
    page = app()
    file.write_text("max_topics = ", "utf-8")
    response = page.get("/api/settings")
    assert response.status_code == 409
    assert "is not valid TOML" in response.json()["error"]
    assert "is not valid TOML" in change(page, 409, max_topics=40)["error"]
    assert file.read_text("utf-8") == "max_topics = "


def test_a_file_that_cannot_be_written_is_explained(
    tmp_path: Path, file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(text: str, file: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(settings_edit, "save", refuse)
    answer = change(app(), 409, max_topics=40)
    assert answer["error"] == f"cannot write {file}: Permission denied"
    assert logged(tmp_path)["event"] == "config.save_failed"


def test_the_file_that_interviewer_config_names_is_changed(
    tmp_path: Path, file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "other.toml"
    other.write_text("port = 9000\n", "utf-8")
    monkeypatch.setenv("INTERVIEWER_CONFIG", str(other))
    assert change(app(), max_topics=40)["file"] == str(other)
    assert other.read_text("utf-8") == "port = 9000\nmax_topics = 40\n"
    assert not file.exists()


def test_another_web_site_cannot_change_a_setting(file: Path) -> None:
    client = TestClient(fake_app(), base_url=URL, headers={"origin": "https://example.com"})
    assert "Only the app's own page" in change(client, 403, max_topics=40)["error"]
    assert not file.exists()


@pytest.mark.parametrize("theirs", ["max_topics = 30\nport = 9000\n", "max_topics = ", "wrong = 1"])
@pytest.mark.parametrize("before", ["max_topics = 30\n", None])
def test_a_change_by_another_program_meanwhile_is_not_overwritten(
    file: Path, monkeypatch: pytest.MonkeyPatch, before: str | None, theirs: str
) -> None:
    if before:
        file.write_text(before, "utf-8")
    page = app()
    check = settings_edit._check

    def change_the_file_too(*arguments: Any) -> None:
        file.write_text(theirs, "utf-8")
        check(*arguments)

    monkeypatch.setattr(settings_edit, "_check", change_the_file_too)
    assert "was changed by another program just now" in change(page, 409, max_levels=2)["error"]
    assert file.read_text("utf-8") == theirs
    assert not list(file.parent.glob("*.tmp"))
