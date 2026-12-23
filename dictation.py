"""
VARNA - Turns spoken punctuation into characters ("question mark" -> "?").
"""

import re

_SYMBOL_MAP = {
    "question mark": "?",
    "exclamation mark": "!",
    "exclamation point": "!",
    "period": ".",
    "full stop": ".",
    "comma": ",",
    "colon": ":",
    "semicolon": ";",
    "at the rate": "@",
    "at sign": "@",
    "at": "@",
    "hash": "#",
    "hashtag": "#",
    "dollar sign": "$",
    "dollar": "$",
    "percent": "%",
    "percent sign": "%",
    "ampersand": "&",
    "and sign": "&",
    "asterisk": "*",
    "star": "*",
    "plus sign": "+",
    "plus": "+",
    "minus sign": "-",
    "minus": "-",
    "equals sign": "=",
    "equals": "=",
    "underscore": "_",
    "hyphen": "-",
    "dash": "-",
    "slash": "/",
    "forward slash": "/",
    "backslash": "\\",
    "open parenthesis": "(",
    "close parenthesis": ")",
    "open bracket": "[",
    "close bracket": "]",
    "open brace": "{",
    "close brace": "}",
    "double quote": '"',
    "single quote": "'",
    "apostrophe": "'",
    "tilde": "~",
    "pipe": "|",
    "greater than": ">",
    "less than": "<",
    "new line": "\n",
    "enter key": "\n",
    "tab key": "\t",
    "space": " ",
    # Multi-character symbols
    "three periods": "...",
    "triple dot": "...",
    "triple dots": "...",
    "dot dot dot": "...",
    "ellipsis": "...",
    "three dots": "...",
}

# These attach to the previous word when typed.
_NO_SPACE_BEFORE = set(".,!?;:)]}\"'>…")

_SYMBOL_PATTERNS = [
    (re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE), _SYMBOL_MAP[name])
    for name in sorted(_SYMBOL_MAP, key=len, reverse=True)
]

_NUMBER_SYMBOL_PATTERN = re.compile(
    r"(\d+)\s+(period|dot|exclamation mark|exclamation|question mark|question|hash|star|asterisk|dash|hyphen|underscore)s?",
    flags=re.IGNORECASE
)


def replace_symbols(text: str) -> str:
    """Replace spoken punctuation/symbol names with actual characters."""
    for pattern, replacement in _SYMBOL_PATTERNS:
        if pattern.search(text):
            text = pattern.sub(lambda _, r=replacement: r, text)

    # Handle number + symbol patterns like "3 periods" → "...", "2 exclamation marks" → "!!"
    def _expand_number(m):
        count = int(m.group(1))
        sym = m.group(2).rstrip("s")  # remove trailing 's'
        char = _SYMBOL_MAP.get(sym, _SYMBOL_MAP.get(sym + " mark", sym))
        return char * min(count, 10)  # cap at 10 to be safe

    text = _NUMBER_SYMBOL_PATTERN.sub(_expand_number, text)

    return text.strip()


def starts_new_word(text: str) -> bool:
    """False for text that belongs directly behind the previous word, like "?"."""
    return text[0] not in _NO_SPACE_BEFORE and any(c.isalnum() or c.isspace() for c in text)
