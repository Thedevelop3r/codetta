"""Renaming a genre across the library: every song tagged with it gets the new name instead.

A song's genre tag may hold several genres as separate values or in one value with ";", "," or
"|" between them ("Hip-Hop; Trap"), the way Your music reads them (``subsonic._split``). Only the
genre being renamed changes: the others, their order and the separators between them stay as they
are. Renaming to a genre the song already has (merging "Hip-Hop" into "Hip Hop") leaves it there once.
"""

from __future__ import annotations

import re

SEPARATOR = re.compile(r"([;,|])")  # kept when splitting, so a value is put back together exactly
MAX_NAME = 200


def check_name(name: str) -> str:
    """The new name, tidied; ValueError (for people) when it can't be a genre."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("Give the genre a name.")
    if len(name) > MAX_NAME:
        raise ValueError(f"That name is too long (at most {MAX_NAME} characters).")
    if SEPARATOR.search(name):
        raise ValueError("A genre's name can't have ; , or | in it: those separate one genre from the next.")
    return name


def rename_in(values: list[str], old: str, new: str) -> list[str] | None:
    """``values`` (a genre tag) with the genre ``old`` (any case) called ``new``; None when ``old``
    isn't there. A second ``new`` that the rename would make (the song had both) is left out."""
    old_key, new_key = old.strip().casefold(), new.strip().casefold()
    seen_new = False
    changed = False
    out = []
    for value in values:
        pieces = SEPARATOR.split(value)  # text, separator, text, ...
        kept: list[str] = []
        for i in range(0, len(pieces), 2):
            text = pieces[i]
            key = text.strip().casefold()
            if key == old_key:
                lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()):]
                text, key, changed = lead + new + trail, new_key, True
            if key == new_key:
                if seen_new:  # already there once: this one goes, with the separator before it
                    continue
                seen_new = True
            if i:
                kept.append(pieces[i - 1])
            kept.append(text)
        joined = "".join(kept).lstrip(";,| ") if kept else ""
        if joined.strip():
            out.append(joined)
    if not changed:
        return None
    return out
