"""
VARNA - Transcript clean-up shared by all speech engines.
"""

import re

_EDGE_PUNCT = re.compile(r"^[\s.,!?;:…\-]+|[\s.,!?;:…\-]+$")
_WORD_PUNCT = ".,!?;:…"

# Whisper tends to invent these when it is given noise or silence.
_HALLUCINATIONS = frozenset({
    "you", "thanks for watching", "thank you for watching",
    "please subscribe", "subscribe", "subtitles by the amara.org community",
    "i'll see you next time", "see you next time",
    "[music]", "(music)", "[blank_audio]", "♪",
})


def strip_edges(text: str) -> str:
    """Lowercase and remove the punctuation speech engines add at the ends."""
    return _EDGE_PUNCT.sub("", text.lower().strip())


def collapse_repeats(text: str) -> str:
    """
    Collapse a transcript that is one phrase repeated back to back.

    "open notepad. open notepad." -> "open notepad"

    Two-word-and-longer phrases collapse from the second repeat on. A single
    word needs three, so "bye bye" survives. Text that merely contains a
    repeat ("type ha ha ha") is left alone.
    """
    words = text.split()
    keys = [w.strip(_WORD_PUNCT).lower() for w in words]
    total = len(keys)
    for size in range(1, total // 2 + 1):
        if total % size:
            continue
        if size == 1 and total < 3:
            continue
        if keys == keys[:size] * (total // size):
            return " ".join(words[:size])
    return text


def is_noise(text: str) -> bool:
    """True for empty text and phrases engines hallucinate from silence."""
    cleaned = strip_edges(text)
    return not any(c.isalnum() for c in cleaned) or cleaned in _HALLUCINATIONS


def clean_transcript(text: str | None) -> str | None:
    """Return a usable transcript, or None if there was no real speech."""
    if not text or is_noise(text):
        return None
    text = collapse_repeats(text.lower().strip())
    return None if is_noise(text) else text
