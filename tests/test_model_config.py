from pathlib import Path

import pytest

from interviewer.config import ConfigError
from interviewer.model_config import DEFAULT_ALLOWED, DEFAULT_MODELS, ModelConfig, load_model_config


def test_defaults_without_a_file(tmp_path: Path) -> None:
    config = load_model_config(tmp_path)
    assert config.models_file is None
    assert config.models == DEFAULT_MODELS
    assert set(config.sources.values()) == {"default"}


def test_file_changes_only_the_roles_it_names(tmp_path: Path) -> None:
    text = "# grader = 'claude-fable-5-2'\n[models]\n\"grader\" = 'claude-opus-5-6'\n"
    # With a byte order mark, as Windows PowerShell 5.1 saves it.
    (tmp_path / "models.toml").write_text(text, encoding="utf-8-sig")
    config = load_model_config(tmp_path)
    assert config.model_for("grader") == "claude-opus-5-6"
    assert config.sources["grader"] == f"{tmp_path / 'models.toml'} line 3"
    assert config.model_for("interviewer") == DEFAULT_MODELS["interviewer"]
    assert config.sources["interviewer"] == "default"


@pytest.mark.parametrize("model", DEFAULT_ALLOWED)
def test_models_allowed_by_default_pass(tmp_path: Path, model: str) -> None:
    (tmp_path / "models.toml").write_text(f"[models]\ninterviewer = '{model}'", encoding="utf-8")
    assert load_model_config(tmp_path).model_for("interviewer") == model


@pytest.mark.parametrize(
    "model", ["claude-fable-5-2", "claude-opus-5-7", "claude-mythos-5-2", "opus", ""]
)
def test_any_other_model_is_refused_with_its_line(tmp_path: Path, model: str) -> None:
    text = f"[models]\ninterviewer = 'claude-haiku-5-5'\ngrader = '{model}'\n"
    (tmp_path / "models.toml").write_text(text, encoding="utf-8")
    with pytest.raises(
        ConfigError, match=f"grader .*models.toml line 3.* '{model}'.*Fable can never"
    ):
        load_model_config(tmp_path)


def test_allowed_models_in_the_file_replace_the_default_list(tmp_path: Path) -> None:
    names = "'claude-haiku-5-5', 'claude-sonnet-5-6', 'claude-opus-5-7'"
    text = f"allowed_models = [{names}]\n[models]\ngrader = '%s'\n"
    file = tmp_path / "models.toml"
    file.write_text(text % "claude-opus-5-7", encoding="utf-8")
    assert load_model_config(tmp_path).model_for("grader") == "claude-opus-5-7"
    file.write_text(text % "claude-opus-5-6", encoding="utf-8")
    with pytest.raises(ConfigError, match="line 3.* may not use the model 'claude-opus-5-6'"):
        load_model_config(tmp_path)


def test_a_default_that_is_no_longer_allowed_is_refused(tmp_path: Path) -> None:
    (tmp_path / "models.toml").write_text("allowed_models = ['claude-haiku-5-5']", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"topic_modeler \(from default\) may not use"):
        load_model_config(tmp_path)


@pytest.mark.parametrize(
    "name",
    [
        "claude-opus-latest",
        "claude-opus",
        "claude-",
        "claude-opus-5-6\\nwrong",
        "claude-opus-5-6\\n",
    ],
)
def test_names_without_a_fixed_version_cannot_be_allowed(tmp_path: Path, name: str) -> None:
    text = f'allowed_models = ["{name}"]\n[models]\ngrader = "{name}"\n'
    (tmp_path / "models.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="line 1.* must be a list of full model names"):
        load_model_config(tmp_path)


def test_the_gate_refuses_fable_even_when_the_list_holds_it() -> None:
    fable = "claude-fable-5-2"
    config = ModelConfig({"grader": fable}, {"grader": "a test"}, (fable,), None)
    with pytest.raises(ConfigError, match="Fable can never"):
        config.model_for("grader")


def test_the_gate_checks_again_when_a_model_is_used() -> None:
    config = ModelConfig(
        {"grader": "claude-fable-5-2"}, {"grader": "a test"}, DEFAULT_ALLOWED, None
    )
    with pytest.raises(ConfigError, match="grader .from a test. may not use"):
        config.model_for("grader")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[models]\ngradr = 'claude-opus-5-6'", "unknown role gradr in .*Known roles: interviewer"),
        ("grader = 'claude-opus-5-6'", r"unknown entry grader in .*under \[models\]"),
        ("models = 'claude-opus-5-6'", r"must be a \[models\] table"),
        ("allowed_models = ['claude-fable-6']", "line 1.* may not hold .*never Fable"),
        ("allowed_models = ['opus']", "line 1.* must be a list of full model names"),
        ("allowed_models = []", "must be a list of full model names"),
        ("allowed_models = 'claude-opus-5-6'", "must be a list of full model names"),
        ("[models]\nallowed_models = ['claude-opus-5-6']", r"must be above the \[models\] line"),
        ("[models]\ngrader = 5", "grader .*line 2.* must be a model name in quotes"),
        ("models = {grader = 'claude-fable-5-2'}", r"grader \(from .*models.toml\) may not use"),
        ("caps = 3", r"must be the tables \[caps.run\] and \[caps.day\]"),
        ("[caps]\nrun = 3", r"wrong entry run under caps .*under \[caps.run\]"),
        ("[caps.week]\nall = 3", "wrong entry week under caps"),
        ("[caps.day]\nclaude-opus-5-7 = 3", r"unknown name claude-opus-5-7 under \[caps.day\]"),
        ("[caps.run]\nall = -1", r"all under \[caps.run\] .* must be a whole number"),
        ("[caps.run]\nall = true", "must be a whole number"),
        ("[caps.run]\nall = '3'", "must be a whole number"),
        ("[models]\ngrader = claude-opus-5-6", "models.toml is not valid TOML: .*line 2"),
    ],
)
def test_bad_file_is_refused_with_the_reason(tmp_path: Path, content: str, message: str) -> None:
    (tmp_path / "models.toml").write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_model_config(tmp_path)
