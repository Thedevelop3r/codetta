"""Your own text for a genre in Your music, shown instead of Wikipedia's bio.

Kept in ``genre-notes.json`` in the config folder: it stays on this server and is never sent anywhere.
"Hip Hop" and "hip-hop" share one text (the same matching as genre bios)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

MAX_TEXT = 5000
MAX_NOTES = 2000


def genre_key(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.casefold())


class GenreNotes:
    def __init__(self, file: Path) -> None:
        self.file = file
        self.lock = threading.Lock()
        try:
            data = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        self.notes: dict[str, str] = {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} \
            if isinstance(data, dict) else {}

    def get(self, name: str) -> str:
        return self.notes.get(genre_key(name), "")

    def set(self, name: str, text: str) -> str:
        """Keep ``text`` for this genre (an empty one forgets it). Raises ValueError for one that can't be kept."""
        key = genre_key(name)
        if not key:
            raise ValueError("That isn't a genre name.")
        text = text.replace("\r\n", "\n").strip()
        if len(text) > MAX_TEXT:
            raise ValueError("Keep it under 5,000 characters.")
        with self.lock:
            if text:
                if key not in self.notes and len(self.notes) >= MAX_NOTES:
                    raise ValueError("You've written texts for too many genres. Remove a few first.")
                self.notes[key] = text
            else:
                self.notes.pop(key, None)
            self._save()
        return text

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".genre-notes-", dir=self.file.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.notes, f, ensure_ascii=False)
            os.replace(tmp, self.file)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
