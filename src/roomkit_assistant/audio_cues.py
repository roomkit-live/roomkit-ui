"""Voice cues in a reply's text, as the chat shows them.

An expressive TTS or a realtime voice performs a cue written inline rather
than reading it: ElevenLabs v3/v4 and Gemini take open-ended ``[laughs]``,
``[whispers]``, ``[rolls dice]``; Vui a closed list (``[laugh]``,
``[breath]``); Gemini 3.8 also ``<laugh>``; Fish Audio ``<whisper>…</whisper>``;
Voxtral ``[emotion=happy]``.  No standard covers them (SSML has pauses and
prosody, not laughter), so the chat reads all of these spellings and shows
each cue as a stage direction: its words without the marks, in muted
italics, a pause as "…".  The voice still performs them; the text the
history keeps is the one the model wrote.

A Markdown link (``[text](url)``, ``[text][ref]``, ``[text]: url``), a task
box (``[x]``) and a bracketed capitalised phrase that is no known cue stay
text.  Pure: no Qt.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass

# Cues a model writes with a capital too ("[Laughs]"); any other bracketed
# phrase must start lowercase to be a cue, so "[Bell Outage Check]" stays text.
_KNOWN = frozenset(
    {
        "laugh", "laughs", "laughing", "laughter", "chuckle", "chuckles", "giggles",
        "sigh", "sighs", "breath", "breathes", "inhale", "inhales", "exhale", "exhales",
        "gasp", "gasps", "cough", "coughs", "hesitate", "hesitates", "clears throat",
        "whisper", "whispers", "whispering", "excited", "excitedly", "slow", "slowly",
        "smiles", "sad", "calm", "pause", "short pause", "long pause",
    }
)  # fmt: skip
_PAUSES = frozenset({"pause", "short pause", "long pause", "break", "silence"})
# Paired or single angle tags the TTSs take; "<p>" or "List<T>" stay text.
_ANGLE = (
    "laugh|laughs|chuckle|sigh|sighs|gasp|cough|breath|inhale|exhale|whisper|whispers|break|pause"
)

_CUE_RE = re.compile(
    # [laughs], [short pause], [emotion=happy]: one to four words, at most 40
    # characters, never a link's text ([text](url), [text][ref], [text]: url)
    # nor its reference ([ref] after "]").
    r"(?<!\])\[(?P<bracket>[A-Za-z][A-Za-z' -]{1,39}?|[a-z]+=[A-Za-z_-]{1,30})\s*\](?![(\[:])"
    # <laugh>, <whisper>…</whisper>, <break time="1s"/>.
    rf"|<(?P<close>/)?(?P<angle>{_ANGLE})(?:\s[^<>]{{0,40}})?\s*/?>",
)


@dataclass(frozen=True)
class Cue:
    """A cue found in a text: where it is, and what the chat shows."""

    start: int
    end: int
    label: str  # "" for a closing tag, shown as nothing
    pause: bool


def _bracket_cue(inner: str) -> tuple[str, bool] | None:
    if "=" in inner:
        return inner.partition("=")[2].replace("_", " "), False
    words = " ".join(inner.split())
    if len(words.split()) > 4:
        return None
    known = words.lower() in _KNOWN
    if not known and not words[:1].islower():
        return None
    return words.lower() if known else words, words.lower() in _PAUSES


def cues(text: str) -> Iterator[Cue]:
    """The cues of *text*, in order."""
    for match in _CUE_RE.finditer(text):
        if match.group("bracket") is not None:
            found = _bracket_cue(match.group("bracket"))
            if found is None:
                continue
            label, pause = found
        else:
            name = match.group("angle").lower()
            pause = name in _PAUSES
            label = "" if match.group("close") else name
        yield Cue(match.start(), match.end(), label, pause)


def without_cues(text: str) -> str:
    """*text* without its cues: what a preview or a title reads."""
    out, last = [], 0
    for cue in cues(text):
        out.append(text[last : cue.start])
        last = cue.end
    out.append(text[last:])
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()


def cue_html(cue: Cue, color: str) -> str:
    """The stage direction a cue shows as: muted italics, a pause as "…"."""
    if not cue.label:
        return ""
    shown = "…" if cue.pause else html.escape(cue.label, quote=False)
    return f'<span style="color:{color}; font-style:italic;">{shown}</span>'


def to_html(text: str, color: str) -> str:
    """Plain *text* as rich text with its cues shown: escaped, cues styled."""
    out, last = [], 0
    for cue in cues(text):
        out.append(html.escape(text[last : cue.start], quote=False))
        out.append(cue_html(cue, color))
        last = cue.end
    out.append(html.escape(text[last:], quote=False))
    return "".join(out)


# A placeholder Markdown passes through untouched (private-use characters).
_MARK_OPEN, _MARK_CLOSE = "", ""
_MARK_RE = re.compile(f"{_MARK_OPEN}(\\d+){_MARK_CLOSE}")
_CODE_RE = re.compile(r"(<pre[^>]*>.*?</pre>|<code[^>]*>.*?</code>)", re.DOTALL)


def mark(text: str) -> tuple[str, list[tuple[Cue, str]]]:
    """*text* with each cue replaced by a placeholder Markdown leaves alone,
    and the cues with the text each replaced, for :func:`unmark`."""
    found: list[tuple[Cue, str]] = []
    out, last = [], 0
    for cue in cues(text):
        out.append(text[last : cue.start])
        out.append(f"{_MARK_OPEN}{len(found)}{_MARK_CLOSE}")
        found.append((cue, text[cue.start : cue.end]))
        last = cue.end
    out.append(text[last:])
    return "".join(out), found


def unmark(rendered: str, found: list[tuple[Cue, str]], color: str) -> str:
    """Rendered HTML with each placeholder shown as its cue, or as the text it
    replaced inside code, where a cue is what the model meant to show."""

    def restore(part: str, as_code: bool) -> str:
        def one(match: re.Match[str]) -> str:
            index = int(match.group(1))
            if index >= len(found):
                return ""
            cue, raw = found[index]
            return html.escape(raw, quote=False) if as_code else cue_html(cue, color)

        return _MARK_RE.sub(one, part)

    pieces = _CODE_RE.split(rendered)
    return "".join(restore(piece, index % 2 == 1) for index, piece in enumerate(pieces))
