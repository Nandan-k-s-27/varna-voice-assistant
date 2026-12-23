"""
VARNA - Finds files in the user's Desktop, Downloads and Documents folders.
"""

import datetime
import os
import re
import time

from transcript import strip_edges
from utils.paths import known_folder

_SEARCH_EXTENSIONS = ("pdf", "docx", "doc", "txt", "xlsx", "pptx", "png", "jpg",
                      "mp4", "zip", "py", "js", "html", "css")


def find_files(query: str, folders=None, limit: int = 200, seconds: float = 15.0) -> list[str]:
    """Find files in Desktop, Downloads and Documents by name, type and age."""
    query = strip_edges(query)
    now = datetime.datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    newer_than = None
    for phrase, moment in (("yesterday", midnight - datetime.timedelta(days=1)),
                           ("today", midnight),
                           ("this week", now - datetime.timedelta(days=7))):
        if re.search(rf"\b{phrase}\b", query):
            newer_than = moment.timestamp()
            query = re.sub(rf"\b{phrase}\b", " ", query)
            break

    words = query.split()
    extensions = [w for w in words if w in _SEARCH_EXTENSIONS]
    words = [w for w in words if w not in _SEARCH_EXTENSIONS and w not in ("from", "file", "files")]
    if not words and not extensions and newer_than is None:
        return []

    deadline = time.monotonic() + seconds
    found: list[str] = []
    for folder in folders or [known_folder(n) for n in ("Desktop", "Downloads", "Documents")]:
        for root, dirs, names in os.walk(folder):
            if time.monotonic() > deadline or len(found) >= limit:
                return found
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
            for filename in names:
                lower = filename.lower()
                if extensions and not lower.endswith(tuple(f".{e}" for e in extensions)):
                    continue
                if not all(w in lower for w in words):
                    continue
                full = os.path.join(root, filename)
                try:
                    if newer_than and os.path.getmtime(full) < newer_than:
                        continue
                except OSError:
                    continue
                found.append(full)
    return found
