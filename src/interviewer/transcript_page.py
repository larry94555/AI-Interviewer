"""``transcript.html`` (STORE-3): all that was said in an interview, as a page to read.

The number of each turn is the one that it has in ``transcript.jsonl``, so also the one that the
audit files name.
"""

from collections.abc import Iterator
from html import escape

from interviewer.interview_store import Interview, Speaker, Turn

PAGE_FILE = "transcript.html"

# The app only notes that a silence was waited out, without any words.
_SPEAKERS: dict[Speaker, str] = {"interviewer": "Interviewer", "user": "You", "app": "No answer"}

_STYLE = """
:root { color-scheme: light dark; }
body { max-width: 48rem; margin: 2rem auto; padding: 0 1rem; font: 1rem/1.5 system-ui, sans-serif; }
section { display: grid; grid-template-columns: 2.5rem 1fr; padding: .6rem; border-radius: 8px; }
section.user { background: light-dark(#eef4fc, #1c2736); }
section:target { outline: 2px solid #257de0; }
h2 { margin: 0; font-size: 1rem; }
p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
section > div { min-width: 0; }
.number { font-weight: 600; text-decoration: none; color: inherit; }
.note { color: light-dark(#595959, #a6a6a6); font-size: .875rem; font-weight: 400; }
.cut { color: light-dark(#b3261e, #f2938c); font-size: .875rem; }
"""


def transcript_page(interview: Interview) -> str:
    """The text of the page, which needs no other file. Each turn has an anchor: ``#turn-5``."""
    content = escape(interview.info.content)
    turns = "\n".join(_turns(interview))
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>Transcript: {content}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        f"<h1>Transcript</h1>\n"
        f'<p class="note">Interview about {content}, '
        f"{interview.info.created.astimezone():%Y-%m-%d %H:%M}. "
        f"The audit files name the turns by these numbers.</p>\n"
        f"{turns}\n</body>\n</html>"
    )


def _turns(interview: Interview) -> Iterator[str]:
    claims = {move.turn: move.claim_id for move in interview.moves}
    claim = None  # chosen by the policy, and its question has not come yet
    # Where the user broke in while a turn was spoken is saved with the next one.
    cuts = {turn.number - 1: turn.previous_cut_at for turn in interview.turns}
    for turn in interview.turns:  # and more of it can be heard later
        if turn.repeated_turn:
            cuts[turn.repeated_turn] = turn.repeated_cut_at
    for turn in interview.turns:
        claim = claims.get(turn.number, claim)
        notes = [_time(turn, interview.turns[0])]
        if turn.speaker != "app" and turn.kind:
            notes.append(turn.kind)
        if claim and turn.asks_first:
            notes.append(f"Question about {claim}")
            claim = None
        yield _turn(turn, " · ".join(notes), cuts.get(turn.number))


def _time(turn: Turn, first: Turn) -> str:
    """Since the first turn. Not below 0, such as after the clock was set back."""
    seconds = max(0, int((turn.started - first.started).total_seconds()))
    return f"{seconds // 60}:{seconds % 60:02}"


def _turn(turn: Turn, notes: str, spoken: int | None) -> str:
    """``spoken``: how many characters were, if the user broke into the sound of a whole text."""
    said = turn.said[:spoken]
    text = f"<p>{escape(said)}</p>" if said else ""
    cut = '<p class="cut">Interrupted here</p>' if turn.interrupted_at is not None else ""
    if spoken is not None and (rest := turn.said[spoken:].strip()):
        cut = '<p class="cut">Interrupted here. The rest was only on the screen:</p>'
        cut += f"<p>{escape(rest)}</p>"
    return (
        f'<section class="{turn.speaker}" id="turn-{turn.number}">'
        f'<a class="number" href="#turn-{turn.number}">{turn.number}</a>'
        f'<div><h2>{_SPEAKERS[turn.speaker]} <span class="note">{escape(notes)}</span></h2>'
        f"{text}{cut}</div></section>"
    )
