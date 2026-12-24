from pathlib import Path

import pytest

from interviewer.config import ConfigError
from interviewer.model_config import ALLOWED_MODELS, DEFAULT_MODELS, ModelConfig, load_model_config


def test_defaults_without_a_file(tmp_path: Path) -> None:
    config = load_model_config(tmp_path)
    assert config.models_file is None
    assert config.models == DEFAULT_MODELS
    assert set(config.sources.values()) == {"default"}


def test_file_changes_only_the_roles_it_names(tmp_path: Path) -> None:
    text = "# grader = 'claude-fable-5-2'\n[models]\n\"grader\" = 'claude-opus-5-5'\n"
    # With a byte order mark, as Windows PowerShell 5.1 saves it.
    (tmp_path / "models.toml").write_text(text, encoding="utf-8-sig")
    config = load_model_config(tmp_path)
    assert config.model_for("grader") == "claude-opus-5-5"
    assert config.sources["grader"] == f"{tmp_path / 'models.toml'} line 3"
    assert config.model_for("interviewer") == DEFAULT_MODELS["interviewer"]
    assert config.sources["interviewer"] == "default"


@pytest.mark.parametrize("model", ALLOWED_MODELS)
def test_allowed_models_pass(tmp_path: Path, model: str) -> None:
    (tmp_path / "models.toml").write_text(f"[models]\ninterviewer = '{model}'", encoding="utf-8")
    assert load_model_config(tmp_path).model_for("interviewer") == model


@pytest.mark.parametrize(
    "model", ["claude-fable-5-2", "claude-opus-5-6", "claude-mythos-5-2", "opus", ""]
)
def test_any_other_model_is_refused_with_its_line(tmp_path: Path, model: str) -> None:
    text = f"[models]\ninterviewer = 'claude-haiku-5-5'\ngrader = '{model}'\n"
    (tmp_path / "models.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=f"grader .*models.toml line 3.* '{model}'.*never Fable"):
        load_model_config(tmp_path)


def test_the_gate_checks_again_when_a_model_is_used() -> None:
    config = ModelConfig({"grader": "claude-fable-5-2"}, {"grader": "a test"}, None)
    with pytest.raises(ConfigError, match="grader .from a test. may not use"):
        config.model_for("grader")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[models]\ngradr = 'claude-opus-5-5'", "unknown role gradr in .*Known roles: interviewer"),
        ("grader = 'claude-opus-5-5'", r"unknown entry grader in .*under \[models\]"),
        ("models = 'claude-opus-5-5'", r"must be a \[models\] table"),
        ("[models]\ngrader = 5", "grader .*line 2.* must be a model name in quotes"),
        ("models = {grader = 'claude-fable-5-2'}", r"grader \(from .*models.toml\) may not use"),
        ("[models]\ngrader = claude-opus-5-5", "models.toml is not valid TOML: .*line 2"),
    ],
)
def test_bad_file_is_refused_with_the_reason(tmp_path: Path, content: str, message: str) -> None:
    (tmp_path / "models.toml").write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_model_config(tmp_path)
