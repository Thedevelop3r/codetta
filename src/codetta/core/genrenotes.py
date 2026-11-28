"""Your own text for a genre in Your music, shown instead of Wikipedia's bio.

Kept in ``genre-notes.json`` in the config folder: it stays on this server and is never sent anywhere.
"Hip Hop" and "hip-hop" share one text (the same matching as genre bios). You can switch back to
Wikipedia's text without losing yours (``wiki``), and switch to yours again later."""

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
        self.notes: dict[str, dict] = {}
        for k, v in (data.items() if isinstance(data, dict) else []):
            if isinstance(v, str):  # the first version kept only the text
                v = {"text": v, "wiki": False}
            if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("text"), str) and v["text"]:
                self.notes[k] = {"text": v["text"], "wiki": bool(v.get("wiki"))}

    def get(self, name: str) -> dict:
        """{"text", "wiki"}: your text ("" for none), and whether Wikipedia's is shown instead for now."""
        n = self.notes.get(genre_key(name))
        return dict(n) if n else {"text": "", "wiki": False}

    def set(self, name: str, text: str | None = None, wiki: bool | None = None) -> dict:
        """Keep ``text`` for this genre (an empty one forgets it), and/or show Wikipedia's instead (``wiki``).
        Raises ValueError for something that can't be kept."""
        key = genre_key(name)
        if not key:
            raise ValueError("That isn't a genre name.")
        with self.lock:
            note = dict(self.notes.get(key) or {"text": "", "wiki": False})
            if text is not None:
                text = text.replace("\r\n", "\n").strip()
                if len(text) > MAX_TEXT:
                    raise ValueError("Keep it under 5,000 characters.")
                if text and key not in self.notes and len(self.notes) >= MAX_NOTES:
                    raise ValueError("You've written texts for too many genres. Remove a few first.")
                note["text"] = text
                note["wiki"] = False  # just written: shown
            if wiki is not None:
                note["wiki"] = bool(wiki)
            if note["text"]:
                self.notes[key] = note
            else:
                self.notes.pop(key, None)
                note = {"text": "", "wiki": False}
            self._save()
        return note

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
