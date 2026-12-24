from pathlib import Path

import pytest

from interviewer.config import ConfigError, load_config


def test_defaults_without_a_file(tmp_path: Path) -> None:
    config = load_config()
    assert config.config_file is None
    assert config.settings.data_dir == tmp_path / "ai-interviewer-data"
    assert config.settings.console_log_level == "WARNING"
    assert config.settings.file_log_level == "INFO"
    assert set(config.sources.values()) == {"default"}


def test_environment_overrides_file_overrides_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = f"data_dir = '{tmp_path / 'mine'}'\nconsole_log_level = 'error'\n"
    # With a byte order mark, as Windows PowerShell 5.1 saves it.
    (tmp_path / "interviewer.toml").write_text(text, encoding="utf-8-sig")
    monkeypatch.setenv("INTERVIEWER_CONSOLE_LOG_LEVEL", "debug")
    config = load_config()
    assert config.settings.data_dir == tmp_path / "mine"
    assert config.settings.console_log_level == "DEBUG"
    assert config.sources == {
        "data_dir": str(tmp_path / "interviewer.toml"),
        "console_log_level": "INTERVIEWER_CONSOLE_LOG_LEVEL",
        "file_log_level": "default",
    }


def test_interviewer_config_names_another_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "other.toml"
    monkeypatch.setenv("INTERVIEWER_CONFIG", str(other))
    with pytest.raises(ConfigError, match="cannot read .*other.toml"):
        load_config()
    other.write_text("file_log_level = 'DEBUG'", encoding="utf-8")
    config = load_config()
    assert config.settings.file_log_level == "DEBUG"
    assert config.sources["file_log_level"] == str(other)
    other.write_text("file_log_level = 'LOUD'", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"file_log_level \(from .*other.toml\)"):
        load_config()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"data_dri = 'x'", "unknown setting data_dri in .*interviewer.toml"),
        (b"data_dir = 'relative/folder'", "data_dir .* must be a full folder path"),
        (b"data_dir = 5", "data_dir .* must be a full folder path"),
        (b'data_dir = "/tmp/bad\\u0000path"', "data_dir .* must be a full folder path"),
        (b'data_dir = "C:/bad\\u0000path"', "data_dir .* must be a full folder path"),
        (b"file_log_level = 'LOUD'", "file_log_level .* must be one of DEBUG, .* not 'LOUD'"),
        (b'data_dir = "C:\\Users\\me"', "not valid TOML: .*line 1.*single quotes"),
        ("data_dir = '/x'".encode("utf-16"), "not saved as UTF-8"),
    ],
)
def test_bad_file_is_refused_with_the_reason(tmp_path: Path, content: bytes, message: str) -> None:
    (tmp_path / "interviewer.toml").write_bytes(content)
    with pytest.raises(ConfigError, match=message):
        load_config()


def test_misspelled_environment_variable_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERVIEWER_DATADIR", "/x")
    with pytest.raises(ConfigError, match="unknown setting INTERVIEWER_DATADIR"):
        load_config()
