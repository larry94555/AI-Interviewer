import json
import random
from pathlib import Path
from typing import get_args

import pytest

from interviewer.cli import main
from interviewer.policy import (
    POLICIES,
    Move,
    Policy,
    PolicyRun,
    Questions,
    breadth_floor,
    goal_default,
)
from interviewer.score import Grade
from interviewer.simulate import PROFILES, simulate
from interviewer.tree import Claim, LineSource, MainTopic, Topic, TopicTree, synthetic_tree

GRADES: tuple[Grade, ...] = get_args(Grade)
TREE = synthetic_tree(1)  # A to D, 3 levels
TOPICS = {topic.id: topic for _, topic in TREE.walk()}
LEVELS = {topic.id: level for level, topic in TREE.walk()}


def _interview(
    policy: Policy, grades: list[Grade], seed: int = 1, expected: int = 30, tree: TopicTree = TREE
) -> list[Move]:
    """The moves when the answers get these grades; one more than the grades, unless it ends."""
    run = PolicyRun(policy, tree, seed, expected)
    moves: list[Move] = []
    for grade in grades:
        if run.move is None:
            return moves
        moves.append(run.move)
        run.answer(grade)
    return moves if run.move is None else [*moves, run.move]


def _topics(moves: list[Move]) -> list[str]:
    return [move.topic_id for move in moves]


def _parent(topic_id: str) -> str:
    return topic_id.rpartition(".")[0]


def _random_grades(seed: int, count: int) -> list[Grade]:
    return random.Random(seed).choices(GRADES, (5, 2, 2, 1), k=count)


def _seed_starting_with_subtopics() -> int:
    """A seed whose first main topic has subtopics."""
    return next(
        seed
        for seed in range(100)
        if TOPICS[_topics(_interview(goal_default, [], seed))[0]].subtopics
    )


SEED = _seed_starting_with_subtopics()


@pytest.mark.parametrize("policy", POLICIES.values(), ids=POLICIES)
def test_the_same_seed_and_grades_give_the_same_moves(policy: Policy) -> None:
    grades = _random_grades(1, 40)
    first = _interview(policy, grades)
    assert first == _interview(policy, grades)
    assert any(first != _interview(policy, grades, seed) for seed in range(2, 6))


@pytest.mark.parametrize("policy", POLICIES.values(), ids=POLICIES)
def test_the_next_moves_are_known_before_the_answer(policy: Policy) -> None:
    grades = _random_grades(2, 40)
    run = PolicyRun(policy, TREE, 1, 30)
    for asked, grade in enumerate(grades):
        if run.move is None:
            break
        current, planned = run.move, run.next_moves()
        assert list(planned) == list(GRADES)
        for other in GRADES:
            moves = _interview(policy, [*grades[:asked], other])
            assert planned[other] == (moves[asked + 1] if len(moves) > asked + 1 else None)
        assert run.move == current  # looking ahead changes nothing
        run.answer(grade)
        assert run.move == planned[grade]


@pytest.mark.parametrize("policy", POLICIES.values(), ids=POLICIES)
def test_no_claim_is_asked_twice_and_each_is_of_its_topic(policy: Policy) -> None:
    for seed in range(20):
        moves = _interview(policy, _random_grades(seed, 200), seed)
        claims = [move.claim_id for move in moves]
        assert len(set(claims)) == len(claims)
        for move in moves:
            assert move.claim_id in [claim.id for claim in TOPICS[move.topic_id].claims]


def test_every_claim_of_a_topic_is_as_likely_to_be_asked() -> None:
    topic = TREE.topics[0]
    runs = 200 * len(topic.claims)
    asked = [next(Questions(random.Random(n)).ask(topic, "")).claim_id for n in range(runs)]
    for claim in topic.claims:
        assert asked.count(claim.id) == pytest.approx(200, abs=60)


@pytest.mark.parametrize("expected", range(1, 60))
def test_the_breadth_floor_stays_within_a_quarter_of_the_questions(expected: int) -> None:
    for tree_seed in range(8):
        tree = synthetic_tree(tree_seed)
        moves = _interview(breadth_floor, ["Met"] * 60, 1, expected, tree)
        assert len(moves) <= 0.25 * expected
        assert len(moves) == min(len(tree.topics), expected // 4)
        assert len(set(_topics(moves))) == len(moves)
        assert set(_topics(moves)) <= {topic.id for topic in tree.topics}


def test_a_short_breadth_floor_samples_the_main_topics_in_random_order() -> None:
    orders = {tuple(_topics(_interview(breadth_floor, ["Met"], s, 8))) for s in range(200)}
    main = {topic.id for topic in TREE.topics}
    assert orders == {(a, b) for a in main for b in main if a != b}


def test_the_goal_default_gives_every_main_topic_a_round_before_any_gets_another() -> None:
    moves = _interview(goal_default, ["Not met"] * 7)
    main = sorted(topic.id for topic in TREE.topics)
    assert sorted(_topics(moves[:4])) == sorted(_topics(moves[4:])) == main


def test_the_goal_default_goes_down_after_met_and_across_at_a_breakdown() -> None:
    grades: list[Grade] = ["Met", "Not met", *GRADES * 5]
    start, down, *across = _interview(goal_default, grades, SEED)
    siblings = {topic.id for topic in TOPICS[start.topic_id].subtopics} - {down.topic_id}
    assert _parent(down.topic_id) == start.topic_id
    breadth = across[: len(siblings)]
    assert set(_topics(breadth)) == siblings  # each once, whatever the answers
    assert LEVELS[across[len(siblings)].topic_id] == 1
    assert across[len(siblings)].reason == "new round"


def test_the_goal_default_checks_the_breadth_at_the_bottom_too() -> None:
    moves = _interview(goal_default, ["Met"] * 12, SEED)
    depth = next(n for n, move in enumerate(moves) if "breadth" in move.reason)
    bottom = moves[depth - 1].topic_id
    assert not TOPICS[bottom].subtopics
    assert _parent(moves[depth].topic_id) == _parent(bottom)


def test_two_partially_met_in_a_row_are_a_breakdown_and_one_is_not() -> None:
    first, again, after = _interview(goal_default, ["Partially met", "Met"], SEED)
    assert again.topic_id == first.topic_id
    assert _parent(after.topic_id) == first.topic_id
    *_, after = _interview(goal_default, ["Partially met", "Partially met"], SEED)
    assert (LEVELS[after.topic_id], after.reason) == (1, "new round")


def test_not_answered_is_no_breakdown_and_starts_a_new_round() -> None:
    *_, after = _interview(goal_default, ["Met", "Not answered"], SEED)
    assert (LEVELS[after.topic_id], after.reason) == (1, "new round")


def test_a_topic_is_asked_about_only_after_the_one_above_was_answered_well() -> None:
    for seed in range(30):
        grades = _random_grades(seed, 100)
        met: set[str] = set()
        for move, grade in zip(_interview(goal_default, grades, seed), grades, strict=False):
            assert LEVELS[move.topic_id] == 1 or _parent(move.topic_id) in met
            if grade == "Met":
                met.add(move.topic_id)


def _small_tree() -> TopicTree:
    """A, B and C with 5 claims each; only A has subtopics, 2 with 15 claims each."""

    def topic(id_: str, claims: int, subtopics: tuple[Topic, ...] = ()) -> MainTopic:
        source = LineSource(file="a.md", first_line=1, last_line=1)
        return MainTopic(
            id=id_,
            title=id_,
            claims=tuple(
                Claim(id=f"{id_}-c{n}", text="x", source=source, difficulty="easy")
                for n in range(1, claims + 1)
            ),
            subtopics=subtopics,
        )

    below = (topic("A.1", 15), topic("A.2", 15))
    return TopicTree(topics=(topic("A", 5, below), topic("B", 5), topic("C", 5)))


def test_the_goal_default_goes_on_below_a_known_main_topic_with_no_claims_left() -> None:
    for seed in range(20):
        moves = _interview(goal_default, ["Met"] * 100, seed, tree=_small_tree())
        assert len(moves) == len({move.claim_id for move in moves}) == 45  # every claim


def test_the_goal_default_does_not_go_below_an_unknown_main_topic() -> None:
    moves = _interview(goal_default, ["Not met"] * 100, tree=_small_tree())
    assert sorted(_topics(moves)) == ["A"] * 5 + ["B"] * 5 + ["C"] * 5


def test_an_unknown_grade_is_refused_and_changes_nothing() -> None:
    run = PolicyRun(goal_default, TREE, SEED, 30)
    before = run.move, run.next_moves()
    with pytest.raises(ValueError, match="unknown grade 'met'"):
        run.answer("met")  # type: ignore[arg-type]
    assert (run.move, run.next_moves()) == before
    run.answer("Met")
    assert run.move == before[1]["Met"]


def test_the_goal_default_ends_when_nothing_it_may_ask_is_left() -> None:
    run = PolicyRun(goal_default, TREE, 1, 30)
    asked = 0
    while run.move is not None:
        run.answer("Partially met")
        asked += 1
    assert asked == sum(len(topic.claims) for topic in TREE.topics)
    assert run.next_moves() == {}
    with pytest.raises(ValueError, match="no question left"):
        run.answer("Met")


def _log(home: Path) -> list[dict[str, object]]:
    text = (home / "ai-interviewer-data" / "logs" / "interviewer.log").read_text("utf-8")
    entries: list[dict[str, object]] = [json.loads(line) for line in text.splitlines()]
    return [entry for entry in entries if entry["event"] == "policy.move"]


def test_replay_prints_and_logs_the_same_moves_each_time(
    isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    command = ["harness", "replay", "--policy", "goal_default", "--profile", "one_branch_deep"]
    assert main([*command, "--questions", "5"]) == 0
    output = capsys.readouterr().out
    assert main([*command, "--questions", "5"]) == 0
    assert output == capsys.readouterr().out
    assert "Asked: 5 of 5 questions" in output
    rows = [line.split(maxsplit=2) for line in output.splitlines()[3:-1]]
    (candidate,) = simulate(TREE, "one_branch_deep", 1, 1)
    for number, (shown, claim, rest) in enumerate(rows, 1):
        assert shown == str(number)
        assert rest.startswith(candidate.grades[claim])
    entries = _log(isolated_home)
    logged = [entry["claims"] for entry in entries]
    assert logged[:5] == [[claim] for _, claim, _ in rows]
    assert [entry["number"] for entry in entries[:5]] == [1, 2, 3, 4, 5]
    assert (entries[0]["node"], entries[0]["reason"]) == (rows[0][1].split("-")[0], "new round")
    assert len(logged) == 10  # only the questions that were asked


@pytest.mark.parametrize("profile", PROFILES)
def test_replay_stops_when_the_policy_does(
    profile: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["harness", "replay", "--policy", "breadth_floor", "--profile", profile]) == 0
    assert "Asked: 4 of 30 questions" in capsys.readouterr().out
