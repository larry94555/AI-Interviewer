import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from interviewer.cli import main
from interviewer.tree import (
    TopicTree,
    TreeError,
    load_tree,
    shape_problems,
    synthetic_tree,
    topic_weights,
)


def _claims(topic: str, count: int = 5) -> list[dict[str, Any]]:
    source = {"file": "a.py", "first_line": 3, "last_line": 9}
    return [
        {"id": f"{topic}-c{n}", "text": "It is so.", "source": source, "difficulty": "easy"}
        for n in range(count)
    ]


def _topic(id_: str, *subtopics: dict[str, Any], claims: int = 5) -> dict[str, Any]:
    return {
        "id": id_,
        "title": f"About {id_}",
        "claims": _claims(id_, claims),
        "subtopics": list(subtopics),
    }


def _tree(*topics: dict[str, Any]) -> dict[str, Any]:
    return {"topics": list(topics)}


def _problems(tree: dict[str, Any]) -> list[tuple[str, str]]:
    return shape_problems(TopicTree.model_validate_json(json.dumps(tree)))


def _weights(tree: dict[str, Any]) -> dict[str, float]:
    weights = topic_weights(TopicTree.model_validate_json(json.dumps(tree)))
    return {weight.topic.id: weight.points for weight in weights}


def _save(folder: Path, tree: object) -> Path:
    file = folder / "topics.json"
    file.write_text(json.dumps(tree), encoding="utf-8-sig")  # as Windows PowerShell 5.1 saves it
    return file


def _logged(folder: Path) -> list[dict[str, Any]]:
    log_file = folder / "ai-interviewer-data" / "logs" / "interviewer.log"
    return [json.loads(line) for line in log_file.read_text("utf-8").splitlines()]


def test_the_limits_themselves_are_allowed() -> None:
    small = _tree(_topic("A", _topic("A.1"), _topic("A.2")), _topic("B"), _topic("C"))
    assert _problems(small) == []
    eight = [_topic(f"A.{n}", claims=15) for n in range(8)]
    large = _tree(_topic("A", *eight), *[_topic(letter) for letter in "BCDEFGH"])
    assert _problems(large) == []


def test_every_node_that_breaks_a_rule_is_named() -> None:
    nine = [_topic(f"B.{n}") for n in range(9)]
    tree = _tree(_topic("A", _topic("A.1", claims=4)), _topic("B", *nine, claims=16))
    assert _problems(tree) == [
        ("level 1", "2 topics, must be 3 to 8"),
        ("A 'About A'", "1 subtopics, must be 2 to 8"),
        ("A.1 'About A.1'", "4 claims, must be 5 to 15"),
        ("B 'About B'", "9 subtopics, must be 2 to 8"),
        ("B 'About B'", "16 claims, must be 5 to 15"),
    ]
    assert _problems(_tree(*[_topic(letter) for letter in "ABCDEFGHI"])) == [
        ("level 1", "9 topics, must be 3 to 8")
    ]
    assert _problems(_tree()) == [("level 1", "0 topics, must be 3 to 8")]


def test_ids_used_twice_are_named() -> None:
    tree = _tree(_topic("A"), _topic("B"), {**_topic("C"), "id": "A"})
    tree["topics"][1]["claims"][0]["id"] = "A-c0"
    assert _problems(tree) == [
        ("B 'About B'", "the id A-c0 is used more than once"),
        ("A 'About C'", "the id A is used more than once"),
    ]


@pytest.mark.parametrize(
    "source",
    [
        {"file": "a.py", "first_line": 3, "last_line": 3},
        {"file": "a.pdf", "page": 1},
        {"file": "a.mp3", "seconds": 0},
    ],
)
def test_a_source_is_lines_or_a_page_or_a_time(tmp_path: Path, source: dict[str, Any]) -> None:
    tree = _tree(_topic("A"))
    tree["topics"][0]["claims"][0]["source"] = source
    loaded = load_tree(_save(tmp_path, tree)).topics[0].claims[0].source
    assert loaded.model_dump() == source


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"id": "1.1"}, r"topics\[0\].claims\[0\].id: String should match pattern"),
        ({"id": "A*-c1"}, "id: String should match pattern"),
        ({"id": "JAN-1"}, "id: String should match pattern"),
        ({"id": "A.1"}, "id: String should match pattern"),
        ({"text": " "}, "text: String should match pattern"),
        ({"difficulty": "tricky"}, "difficulty: Input should be 'easy', 'medium' or 'hard'"),
        ({"grade": 1}, "grade: Extra inputs are not permitted"),
        (
            {"source": {"file": "a.py"}},
            "source: needs one of: first_line and last_line, page, seconds",
        ),
        (
            {"source": {"file": "a.py", "page": 1, "seconds": 2}},
            "seconds: Extra inputs are not permitted",
        ),
        ({"source": {"file": "a.py", "first_line": 2}}, "last_line: Field required"),
        ({"source": {"file": "a.py", "first_line": 2, "last_line": 1}}, "before first_line"),
        ({"source": {"file": "a.py", "page": "1"}}, "page: Input should be a valid integer"),
    ],
)
def test_a_claim_that_does_not_match_the_schema_is_refused(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    tree = _tree(_topic("A"))
    tree["topics"][0]["claims"][0].update(change)
    with pytest.raises(TreeError, match=message):
        load_tree(_save(tmp_path, tree))


@pytest.mark.parametrize("id_", ["1.1", "JAN-1", "JAN1", "a", "A.", "A*", "A-c1", "A\n"])
def test_topic_ids_that_a_spreadsheet_could_change_are_refused(tmp_path: Path, id_: str) -> None:
    with pytest.raises(TreeError, match=r"topics\[0\].id: String should match pattern"):
        load_tree(_save(tmp_path, _tree({**_topic("A"), "id": id_})))


@pytest.mark.parametrize(
    ("place", "valid"),
    [
        ({"first_line": 2, "last_line": 3}, True),
        ({"page": 1}, True),
        ({"seconds": 1.5}, True),
        ({}, False),
        ({"first_line": 2}, False),
        ({"last_line": 2}, False),
        ({"page": 1, "seconds": 2}, False),
        ({"first_line": 2, "last_line": 3, "page": 1}, False),
        ({"page": None}, False),
    ],
)
def test_the_json_schema_and_the_loader_agree_on_sources(
    tmp_path: Path, place: dict[str, Any], valid: bool
) -> None:
    schema = TopicTree.model_json_schema()
    Draft202012Validator.check_schema(schema)
    tree = _tree(_topic("A"))
    tree["topics"][0]["claims"][0]["source"] = {"file": "a", **place}
    assert Draft202012Validator(schema).is_valid(tree) == valid
    if valid:
        load_tree(_save(tmp_path, tree))
    else:
        with pytest.raises(TreeError):
            load_tree(_save(tmp_path, tree))


def test_files_that_cannot_be_read_are_refused(tmp_path: Path) -> None:
    file = tmp_path / "topics.json"
    with pytest.raises(TreeError, match="cannot read .*topics.json: No such file"):
        load_tree(file)
    file.write_text("{", encoding="utf-8")
    with pytest.raises(TreeError, match="not a topic tree:\n  the file: Invalid JSON"):
        load_tree(file)
    file.write_bytes(b"\xff\xfe{")
    with pytest.raises(TreeError, match="not saved as UTF-8"):
        load_tree(file)
    with pytest.raises(TreeError, match=r"topics\[4\].*\n  and 5 more$"):
        load_tree(_save(tmp_path, {"topics": [1] * 10}))


def test_nesting_without_end_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "topics.json"
    file.write_text('{"topics": [' + '{"subtopics": [' * 100_000, encoding="utf-8")
    with pytest.raises(TreeError, match="not a topic tree"):
        load_tree(file)


@pytest.mark.parametrize("levels", [1, 2, 3, 4])
def test_synthetic_trees_keep_the_shape_rules(tmp_path: Path, levels: int) -> None:
    for seed in range(5):
        tree = synthetic_tree(seed, levels)
        assert shape_problems(tree) == []
        assert max(level for level, _ in tree.walk()) == levels
        assert tree == synthetic_tree(seed, levels)
    assert synthetic_tree(0, levels) != synthetic_tree(1, levels)
    assert load_tree(_save(tmp_path, tree.model_dump(mode="json"))) == tree


def test_walk_gives_each_topic_before_its_subtopics() -> None:
    tree = _tree(_topic("A", _topic("A.1", _topic("A.1.1")), _topic("A.2")), _topic("B"))
    walked = TopicTree.model_validate_json(json.dumps(tree)).walk()
    assert [(level, topic.id) for level, topic in walked] == [
        (1, "A"),
        (2, "A.1"),
        (3, "A.1.1"),
        (2, "A.2"),
        (1, "B"),
    ]


def test_tree_check_passes_a_valid_tree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = _save(
        tmp_path, _tree(_topic("A", _topic("A.1"), _topic("A.2")), _topic("B"), _topic("C"))
    )
    assert main(["tree", "check", str(file)]) == 0
    assert capsys.readouterr().out == "OK: 5 topics, 25 claims, no shape problems\n"
    loaded = _logged(tmp_path)[-1]
    assert loaded["event"] == "tree.loaded"
    assert (loaded["topics"], loaded["levels"], loaded["claims"]) == (5, 2, 25)


def test_tree_check_prints_and_logs_the_problems(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = _save(tmp_path, _tree(_topic("A"), _topic("B", claims=2)))
    assert main(["tree", "check", str(file)]) == 1
    output = capsys.readouterr()
    assert output.out.splitlines() == [
        "level 1: 2 topics, must be 3 to 8",
        "B 'About B': 2 claims, must be 5 to 15",
    ]
    assert f"interviewer: {file} has shape problems: 2" in output.err
    event = _logged(tmp_path)[-1]
    assert (event["event"], event["problems"]) == ("tree.shape_error", 2)
    assert "About" not in json.dumps(event)


def test_tree_check_stops_at_a_file_that_is_no_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["tree", "check", str(_save(tmp_path, {}))]) == 1
    assert "topics: Field required" in capsys.readouterr().err
    assert _logged(tmp_path)[-1]["event"] == "tree.load_error"


def _chain(levels: int, id_: str = "A") -> dict[str, Any]:
    return _topic(id_, *([_chain(levels - 1, f"{id_}.1")] if levels > 1 else []))


@pytest.mark.parametrize(
    ("levels", "shares"),
    [(1, [100]), (2, [80, 20]), (3, [62, 31, 7]), (4, [56, 28, 13, 3])],
)
def test_the_default_shares_depend_on_the_number_of_levels(levels: int, shares: list[int]) -> None:
    assert list(_weights(_tree(_chain(levels))).values()) == shares


def test_own_shares_are_split_equally_among_subtopics() -> None:
    # The content of Larry's worked examples in Goal.md: 4 topics with 4 subtopics, 75 / 25.
    topics = [_topic(a, *[_topic(f"{a}.{n}") for n in range(1, 5)]) for a in "ABCD"]
    weights = _weights({**_tree(*topics), "level_shares": [75, 25]})
    assert len(weights) == 20
    for id_, points in weights.items():
        assert points == (1.5625 if "." in id_ else 18.75)


def test_importance_splits_every_level_between_the_main_topics() -> None:
    tree = _tree(_topic("A", _topic("A.1"), _topic("A.2")), _topic("B", _topic("B.1")))
    tree["topics"][0]["importance"] = 3
    assert _weights(tree) == pytest.approx({"A": 60, "A.1": 7.5, "A.2": 7.5, "B": 20, "B.1": 5})


def test_a_topic_without_subtopics_takes_the_shares_below_it() -> None:
    deep = _topic("A", _topic("A.1", _topic("A.1.1"), _topic("A.1.2")), _topic("A.2"))
    assert _weights(_tree(deep, _topic("B"))) == pytest.approx(
        {"A": 31, "A.1": 7.75, "A.1.1": 0.875, "A.1.2": 0.875, "A.2": 9.5, "B": 50}
    )


@pytest.mark.parametrize("levels", [1, 2, 3, 4])
def test_weights_add_to_100_and_branches_to_their_part(levels: int) -> None:
    for seed in range(5):
        tree = synthetic_tree(seed, levels)
        weights = topic_weights(tree)
        assert [(weight.level, weight.topic) for weight in weights] == list(tree.walk())
        assert sum(weight.points for weight in weights) == pytest.approx(100)
        for main_topic in tree.topics:
            branch = [w.points for w in weights if w.topic.id[0] == main_topic.id]
            assert sum(branch) == pytest.approx(100 / len(tree.topics))


@pytest.mark.parametrize(
    ("levels", "shares", "problem"),
    [
        (5, None, "there is no default for 5 levels, only for 1 to 4; set level_shares"),
        (2, [100], "level_shares has 1 shares, but the tree has 2 levels; correct it, or remove"),
        (5, [100], "level_shares has 1 shares, but the tree has 5 levels$"),
        (2, [80, 19.99], "level_shares adds to 99.99, must be 100"),
    ],
)
def test_shares_that_do_not_fit_the_tree_are_a_problem(
    levels: int, shares: list[float] | None, problem: str
) -> None:
    tree = {**_tree(_chain(levels)), "level_shares": shares}
    node, message = _problems(tree)[-1]
    assert node == "level shares"
    assert re.match(problem, message)
    with pytest.raises(TreeError, match=problem):
        _weights(tree)


def test_shares_with_decimals_and_for_deeper_trees_are_allowed() -> None:
    decimals = _weights({**_tree(_chain(3)), "level_shares": [70.1, 19.8, 10.1]})
    assert list(decimals.values()) == [70.1, 19.8, 10.1]
    weights = _weights({**_tree(_chain(5)), "level_shares": [50, 25, 13, 9, 3]})
    assert list(weights.values()) == [50, 25, 13, 9, 3]


def test_shares_and_importance_outside_the_schema_are_refused(tmp_path: Path) -> None:
    for shares in ([100, 0], [120, -20], ["100"]):
        with pytest.raises(TreeError, match=r"level_shares\[\d\]: Input should be"):
            load_tree(_save(tmp_path, {**_tree(_chain(2)), "level_shares": shares}))
    for importance in (0, -1, 101, "2"):
        tree = _tree({**_topic("A"), "importance": importance})
        with pytest.raises(TreeError, match=r"topics\[0\].importance: Input should be"):
            load_tree(_save(tmp_path, tree))
    below = _tree(_topic("A", {**_topic("A.1"), "importance": 2}))
    with pytest.raises(TreeError, match=r"subtopics\[0\].importance: Extra inputs"):
        load_tree(_save(tmp_path, below))


def test_tree_weights_prints_every_topic(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    deep = _topic("A", _topic("A.1"), _topic("A.2"))
    tree = _tree(deep, _topic("B"))
    assert main(["tree", "weights", str(_save(tmp_path, tree))]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Level shares: 80 / 20  (default)",
        "  Points  Topic",
        " 40.0000  A About A",
        "  5.0000    A.1 About A.1",
        "  5.0000    A.2 About A.2",
        " 50.0000  B About B  (no subtopics: has the shares of levels 1 to 2)",
        "100.0000  Total",
    ]
    file = _save(tmp_path, {**tree, "level_shares": [75, 25]})
    assert main(["tree", "weights", str(file)]) == 0
    assert capsys.readouterr().out.startswith(f"Level shares: 75 / 25  ({file})\n")


def test_tree_weights_stops_at_shares_that_do_not_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = _save(tmp_path, {**_tree(_chain(2)), "level_shares": [75, 20]})
    assert main(["tree", "weights", str(file)]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert f"{file}: level shares: level_shares adds to 95, must be 100" in output.err
    assert _logged(tmp_path)[-1]["event"] == "tree.shape_error"
