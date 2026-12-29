import json
import random
from dataclasses import replace
from pathlib import Path
from typing import get_args

import pytest

from interviewer.accuracy import CALIBRATIONS, ScoringSnapshot, accuracy, sample_chance
from interviewer.cli import main
from interviewer.policy import (
    BREADTH,
    POLICIES,
    Move,
    Policy,
    PolicyRun,
    Questions,
    adaptive,
    goal_default,
)
from interviewer.score import SCORING_RULE, Grade, counted, topic_scores
from interviewer.simulate import PROFILES, simulate
from interviewer.tree import (
    Claim,
    LineSource,
    MainTopic,
    Topic,
    TopicTree,
    TreeError,
    synthetic_tree,
)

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


def _floor(moves: list[Move]) -> list[Move]:
    return [move for move in moves if move.reason == "breadth floor"]


@pytest.mark.parametrize("expected", range(1, 60))
def test_the_breadth_floor_stays_within_a_quarter_of_the_questions(expected: int) -> None:
    for tree_seed in range(8):
        tree = synthetic_tree(tree_seed)
        moves = _floor(_interview(adaptive, ["Met"] * 20, 1, expected, tree))
        assert len(moves) <= 0.25 * expected
        assert len(moves) == min(len(tree.topics), expected // 4)
        assert len(set(_topics(moves))) == len(moves)
        assert set(_topics(moves)) <= {topic.id for topic in tree.topics}


def test_a_short_breadth_floor_samples_the_main_topics_in_random_order() -> None:
    orders = {tuple(_topics(_floor(_interview(adaptive, ["Met"] * 4, s, 8)))) for s in range(200)}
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


def test_not_answered_is_a_breakdown_like_not_met() -> None:
    skipped = _interview(goal_default, ["Met", "Not answered"], SEED)
    assert skipped == _interview(goal_default, ["Met", "Not met"], SEED)
    assert skipped[-1].reason == BREADTH


def test_a_topic_is_asked_about_only_after_the_one_above_was_answered_well() -> None:
    for seed in range(30):
        grades = _random_grades(seed, 100)
        met: set[str] = set()
        for move, grade in zip(_interview(goal_default, grades, seed), grades, strict=False):
            assert LEVELS[move.topic_id] == 1 or _parent(move.topic_id) in met
            if grade == "Met":
                met.add(move.topic_id)


def _grades_by_topic(moves: list[Move], grades: list[Grade]) -> dict[str, list[Grade]]:
    """As they count: Not answered is Not met."""
    given: dict[str, list[Grade]] = {}
    for move, grade in zip(moves, grades, strict=False):
        given.setdefault(move.topic_id, []).append(counted(grade))
    return given


def _broke_down(grades: list[Grade]) -> bool:
    return "Not met" in grades or any(
        pair == ("Partially met", "Partially met") for pair in zip(grades, grades[1:], strict=False)
    )


def _chance(topic_id: str, moves: list[Move], grades: list[Grade]) -> float:
    """P_t in percent, from the score code itself; 0 for a topic without answers."""
    asked = {move.claim_id: grade for move, grade in zip(moves, grades, strict=False)}
    topics = accuracy(topic_scores(TREE, asked)).topics
    return next((100 * t.chance for t in topics if t.score.weight.topic.id == topic_id), 0)


def _first_round(answers: list[Grade], seed: int = 1) -> list[Move]:
    """The moves after a floor of 4 answered well, when the next answers get these grades."""
    floor: list[Grade] = ["Met"] * 4
    return _interview(adaptive, [*floor, *answers], seed)[4:]


def test_adaptive_asks_about_a_topic_until_it_is_covered_and_then_goes_down() -> None:
    for seed in range(20):
        grades: list[Grade] = ["Met"] * 30
        moves = _interview(adaptive, grades, seed)
        start = moves[4].topic_id
        end = next(n for n in range(4, 30) if moves[n].topic_id != start)
        assert _chance(start, moves[: end - 1], grades) < 90 <= _chance(start, moves[:end], grades)
        if TOPICS[start].subtopics:
            assert _parent(moves[end].topic_id) == start
            assert moves[end].reason == "answered well, so one level down"
        else:
            assert moves[end].reason == "new round"


def test_adaptive_goes_below_a_topic_only_when_it_is_covered_and_never_broke_down() -> None:
    went_down = 0
    for seed in range(60):
        grades = random.Random(seed).choices(GRADES, (20, 2, 1, 1), k=150)
        moves = _interview(adaptive, grades, seed)
        asked: set[str] = set()
        for n, move in enumerate(moves):
            above = _parent(move.topic_id)
            if above and move.topic_id not in asked:
                went_down += 1
                given = _grades_by_topic(moves[:n], grades)[above]
                assert "Met" in given
                assert not _broke_down(given)
                assert _chance(above, moves[:n], grades) >= 90
            asked.add(move.topic_id)
    assert went_down > 100


def _down_one_level() -> tuple[int, list[Grade]]:
    """A seed and the grades up to the first question on a subtopic with siblings."""
    for seed in range(100):
        moves = _interview(adaptive, ["Met"] * 20, seed)
        n = next((n for n, move in enumerate(moves) if _parent(move.topic_id)), None)
        if n is not None and moves[n].reason == "answered well, so one level down":
            return seed, ["Met"] * n
    raise AssertionError("no seed goes down")


@pytest.mark.parametrize("breakdown", [["Not met"], ["Partially met", "Partially met"]])
def test_adaptive_checks_each_sibling_once_at_a_breakdown(breakdown: list[Grade]) -> None:
    seed, before = _down_one_level()
    # Whatever the siblings' answers are, each gets one question.
    grades: list[Grade] = [*before, *breakdown, *GRADES * 5]
    moves = _interview(adaptive, grades, seed)
    broken = moves[len(before)].topic_id
    after = moves[len(before) + len(breakdown) :]
    siblings = {topic.id for topic in TOPICS[_parent(broken)].subtopics} - {broken}
    assert sorted(_topics(after[: len(siblings)])) == sorted(siblings)
    assert {move.reason for move in after[: len(siblings)]} == {BREADTH}
    assert after[len(siblings)].reason == "new round"


def test_adaptive_breakdown_rule() -> None:
    def reason(*answers: Grade) -> str:
        return _first_round(list(answers))[-1].reason

    assert reason("Not met") == "new round"
    assert reason("Partially met") == "not sure enough of this topic yet"
    assert reason("Partially met", "Met") == "not sure enough of this topic yet"
    assert reason("Partially met", "Partially met") == "new round"


def test_adaptive_moves_on_to_another_topic_after_not_answered() -> None:
    for seed in range(20):
        first, after = _first_round(["Not answered"], seed)
        assert after.reason == "new round"
        assert after.topic_id != first.topic_id


def test_a_skipped_question_counts_as_wrong_but_the_next_round_goes_elsewhere() -> None:
    """Codex's example: the grades count the same, and only a skip moves on to another topic."""
    topics = tuple(topic.model_copy(update={"subtopics": ()}) for topic in _small_tree().topics)
    claims = topics[0].claims
    tree = TopicTree(
        topics=tuple(
            topic.model_copy(
                update={
                    "claims": tuple(
                        claims[0].model_copy(update={"id": f"{topic.id}-c{n}"}) for n in range(1, 7)
                    )
                }
            )
            for topic in topics
        )
    )
    differs = 0
    for seed in range(20):
        answers: list[Grade] = ["Met", "Not met", "Not met"]
        *_, last, wrong = _interview(adaptive, [*answers, "Not met"], seed, tree=tree)
        *_, same, skipped = _interview(adaptive, [*answers, "Not answered"], seed, tree=tree)
        assert last == same
        assert skipped.topic_id != last.topic_id
        differs += wrong != skipped
    assert differs


def test_adaptive_starts_with_the_main_topics_that_the_floor_had_no_room_for() -> None:
    for seed in range(20):
        moves = _interview(adaptive, ["Not met"] * 6, seed, expected=8)
        assert [move.reason for move in moves[:3]] == [
            "breadth floor",
            "breadth floor",
            "new round",
        ]
        assert set(_topics(moves[:4])) == {topic.id for topic in TREE.topics}


def test_adaptive_rounds_start_where_the_accuracy_gains_most() -> None:
    """D counts 50 times as much, so its next answer is worth more than any other."""
    topics = tuple(
        topic.model_copy(update={"importance": 50.0 if topic.id == "D" else 1.0})
        for topic in TREE.topics
    )
    tree = TREE.model_copy(update={"topics": topics})
    for seed in range(20):
        moves = _interview(adaptive, ["Not met"] * 5, seed, tree=tree)
        assert _topics(moves[4:]) == ["D", "D"]


@pytest.mark.parametrize("profile", PROFILES)
def test_adaptive_ends_only_when_topics_it_may_reach_are_covered_or_used_up(profile: str) -> None:
    (candidate,) = simulate(TREE, profile, 1, 3)
    run = PolicyRun(adaptive, TREE, 3, 30)
    moves: list[Move] = []
    grades: list[Grade] = []
    while run.move is not None:
        moves.append(run.move)
        grades.append(candidate.grades[run.move.claim_id])
        run.answer(grades[-1])
    given = _grades_by_topic(moves, grades)
    used = {move.claim_id for move in moves}
    for topic_id, topic in TOPICS.items():
        above = given.get(_parent(topic_id), [])
        well = "Met" in above and not _broke_down(above)
        if LEVELS[topic_id] == 1 or (well and _chance(_parent(topic_id), moves, grades) >= 90):
            used_up = used.issuperset(claim.id for claim in topic.claims)
            assert used_up or _chance(topic_id, moves, grades) >= 90
        else:
            assert topic_id not in given


def test_adaptive_goes_deep_in_the_one_branch_that_is_known() -> None:
    (candidate,) = simulate(TREE, "one_branch_deep", 1, 1)
    run = PolicyRun(adaptive, TREE, 1, 30)
    asked: list[str] = []
    while run.move is not None and len(asked) < 30:
        asked.append(run.move.topic_id)
        run.answer(candidate.grades[run.move.claim_id])
    known = next(t.id for t in TREE.topics if candidate.truth[t.claims[0].id] == "Met")
    assert {topic_id[0] for topic_id in asked if LEVELS[topic_id] > 1} == {known}
    assert set("ABCD") <= set(asked)


def test_adaptive_asks_less_of_each_topic_with_a_lower_target() -> None:
    def asked(target: float) -> int:
        count = 0
        run = PolicyRun(adaptive, TREE, SEED, 30, target=target)
        while run.move:
            run.answer("Met")
            count += 1
        return count

    assert asked(50) < asked(90)


def test_adaptive_refuses_a_topic_with_too_many_claims() -> None:
    topic = TREE.topics[0]
    claims = tuple(topic.claims[0].model_copy(update={"id": f"A-c{n}"}) for n in range(1, 17))
    big = topic.model_copy(update={"claims": claims})
    tree = TREE.model_copy(update={"topics": (big, *TREE.topics[1:])})
    with pytest.raises(TreeError, match="topic A has 16 claims"):
        PolicyRun(adaptive, tree, 1, 30)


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


def test_adaptive_does_not_go_below_a_topic_with_no_claims_left_that_broke_down() -> None:
    """One Met and 4 Not answered: nothing is left to ask of A, and it was not answered well."""
    for seed in range(20):
        run = PolicyRun(adaptive, _small_tree(), seed, 30)
        asked: list[str] = []
        while run.move is not None:
            topic_id = run.move.topic_id
            first_of_a = topic_id == "A" and "A" not in asked
            asked.append(topic_id)
            run.answer("Met" if first_of_a else "Not answered" if topic_id == "A" else "Not met")
        assert asked.count("A") == 5
        assert set(asked) == {"A", "B", "C"}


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
    command = ["harness", "replay", "--policy", "adaptive", "--profile", profile]
    assert main([*command, "--questions", "5000"]) == 0
    last = capsys.readouterr().out.splitlines()[-1]
    asked = int(last.removeprefix("Asked: ").removesuffix(" of 5000 questions"))
    assert 4 < asked < sum(len(topic.claims) for topic in TOPICS.values())


def test_adaptive_does_not_end_while_the_accuracy_shown_is_below_the_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With v1, 5 of 6 claims Met are 90.3 before the calibration, but 89.9 with it, as shown."""
    steps = replace(CALIBRATIONS["v1"], rule=SCORING_RULE)
    monkeypatch.setitem(CALIBRATIONS, "steps of v1", steps)
    snapshot = ScoringSnapshot(priors="v1", calibration="steps of v1")
    assert sample_chance((0, 0, 5), 6, 1, snapshot) > 0.9
    claim = {"text": "It is so.", "source": {"file": "a.md", "page": 1}, "difficulty": "easy"}
    topics = [
        {
            "id": id_,
            "title": id_,
            "importance": 1,
            "claims": [claim | {"id": f"{id_}-c{n}"} for n in range(1, 7)],
        }
        for id_ in "ABC"
    ]
    tree = TopicTree.model_validate_json(json.dumps({"topics": topics}))
    run = PolicyRun(POLICIES["adaptive"], tree, seed=1, expected=30, snapshot=snapshot)
    asked: dict[str, Grade] = {}
    while run.move is not None:
        asked[run.move.claim_id] = "Met"
        run.answer("Met")
    result = accuracy(topic_scores(tree, asked), snapshot)
    assert all(topic.reported() >= 90 for topic in result.topics)
    assert len(asked) == 18
