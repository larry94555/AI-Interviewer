"""The spoken controls (VOICE-7): what the user can say that is no answer to the question."""

import re
from typing import Literal

Control = Literal["wait", "repeat", "rephrase", "skip"]

_IT = "(it|that|this|the question|that question|this question|this one|that one)"
_ASK = "((can|could|would|will) (you|we)|(id|i would) like (you )?to|i want (you )?to|lets)"
_TIME = "(a|one|just a|just one) (moment|minute|second|sec)"
_OTHERWISE = "(differently|(in )?another way|in (other|different|simpler) words)"

_CONTROLS: dict[Control, str] = {
    "wait": f"((wait|hold on|hang on)( {_TIME})?|{_TIME}|give me {_TIME}"
    "|((wait|hold on|hang on) )?let me think)",
    "repeat": f"({_ASK} )?(repeat( {_IT})?|say {_IT}( again| once more))"
    "( again| once more| one more time)?|what was the question( again)?",
    "rephrase": f"({_ASK} )?(re ?phrase( {_IT})?|(ask|say|put) {_IT} {_OTHERWISE})",
    "skip": f"({_ASK} )?skip( {_IT})?|next question",
}
# What people say around it, and a word that they begin with twice.
_AROUND = re.compile(
    r"^((oh|um|uh|hm+|ok|okay|sorry|well|hey|please) )+|( (please|thanks|thank you))+$"
)
_TWICE = re.compile(r"^(\w+)( \1)+\b")


def spoken_control(text: str) -> Control | None:
    """The control that this is, if it is nothing else.

    With any other word it is an answer, such as "Wait, it locks the file first". Only English.
    """
    words = " ".join(re.findall(r"\w+", re.sub("['\u2019]", "", text.casefold())))
    words = _TWICE.sub(r"\1", _AROUND.sub("", words))
    words = re.sub(r"\b(you|we) please\b", r"\1", words)
    return next((name for name, said in _CONTROLS.items() if re.fullmatch(said, words)), None)
