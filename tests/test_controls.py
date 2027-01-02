"""What counts as a spoken control, and what is an answer."""

import pytest

from interviewer.controls import spoken_control


@pytest.mark.parametrize(
    ("control", "texts"),
    [
        (
            "wait",
            ["Wait.", "Wait, wait!", "Hold on a second.", "One moment, please.", "Just a sec"],
        ),
        ("wait", ["Um, let me think.", "Hang on, let me think.", "Give me a minute."]),
        ("repeat", ["Repeat that.", "Can you repeat the question, please?", "Say that again."]),
        ("repeat", ["Sorry, could you please say it once more?", "What was the question?"]),
        (
            "repeat",
            ["I'd like you to repeat that.", "Please repeat.", "Repeat that one more time."],
        ),
        (
            "rephrase",
            ["Can you rephrase?", "Re-phrase that, please.", "Could you say it differently"],
        ),
        ("rephrase", ["Would you ask the question in other words?", "Put that another way."]),
        (
            "skip",
            ["Skip.", "Skip this question.", "Can we skip that?", "I’d like to skip this one."],
        ),
        ("skip", ["Let's skip it", "Next question, please."]),
    ],
)
def test_a_control_is_known_however_it_is_said(control: str, texts: list[str]) -> None:
    assert [spoken_control(text) for text in texts] == [control] * len(texts)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Please.",
        "Wait, it locks the file first.",
        "It waits.",
        "The loop can repeat that.",
        "Repeat that step for each file.",
        "They skip it.",
        "Skip the empty lines.",
        "I don't know.",
        "You could say that.",
    ],
)
def test_an_answer_is_no_control(text: str) -> None:
    assert spoken_control(text) is None
