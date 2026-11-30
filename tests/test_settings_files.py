"""Settings files: a failed save leaves no temp file, secrets stay owner-only, important files reach the disk."""

import json
import os
import stat

import pytest

from codetta.core.activity import ActivityLog
from codetta.core.covers import CoverCache
from codetta.core.discogs import DiscogsToken
from codetta.core.listenbrainz import Scrobbler
from codetta.core.notifications import Notifications
from codetta.core.onboarding import OnboardingStore
from codetta.core.organize import PRESETS, load_pattern, save_pattern
from codetta.core.subsonic import SubsonicStore
from codetta.core.undo import ArtStore


@pytest.fixture
def full_disk(monkeypatch):
    """Every rename fails, as on a full or read-only disk."""

    def fail(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", fail)
    return monkeypatch


def _left_over(folder):
    return [p.name for p in folder.iterdir() if p.name.startswith(".") or p.suffix == ".tmp"]


# --- These five used to leave a temp file behind --------------------------------------------


def test_notifications_failed_save_is_quiet_and_clean(tmp_path, full_disk):
    notes = Notifications(tmp_path / "notifications.json")
    assert notes.add("info", "Hello") is not None  # still works until restart
    assert _left_over(tmp_path) == []


def test_onboarding_failed_save_leaves_no_temp_file(tmp_path, full_disk):
    with pytest.raises(OSError):
        OnboardingStore(tmp_path / "onboarding.json").mark("library")
    assert _left_over(tmp_path) == []


def test_organize_failed_save_keeps_the_old_pattern(tmp_path, monkeypatch):
    file = tmp_path / "organize.json"
    save_pattern(file, PRESETS[0][1])

    def fail(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        save_pattern(file, PRESETS[1][1])
    monkeypatch.undo()
    assert load_pattern(file) == PRESETS[0][1]
    assert _left_over(tmp_path) == []


def test_cover_cache_failed_save_leaves_no_temp_file(tmp_path, full_disk):
    CoverCache(tmp_path)._store(tmp_path / "a.jpg", b"\xff\xd8\xff")
    assert _left_over(tmp_path) == []


def test_activity_log_trim_leaves_no_temp_file(tmp_path, full_disk):
    log = ActivityLog(tmp_path / "activity.jsonl", keep=2)
    log._entries.extend({"id": i} for i in range(3))
    log._rewrite()  # trimming fails: the full log stays, and nothing else appears
    assert _left_over(tmp_path) == []


# --- Secrets stay owner-only ------------------------------------------------------------------


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_secret_files_are_owner_only(tmp_path):
    DiscogsToken(tmp_path / "discogs.json").save("a-token")
    SubsonicStore(tmp_path / "subsonic.json").save()
    scrobbler = Scrobbler(tmp_path, enabled=lambda: True)
    scrobbler.set_token("a-token")
    for name in ("discogs.json", "subsonic.json", "listenbrainz.json"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600, name


# --- Saves that must survive a power cut, and caches that don't need to -------------------------


@pytest.fixture
def synced(monkeypatch):
    calls = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (calls.append(fd), real(fd)))
    return calls


def test_saved_covers_for_undo_reach_the_disk(tmp_path, synced):
    ArtStore(tmp_path).save(b"cover bytes")
    assert synced  # written once and never again, so an empty file after a power cut would stick


def test_pending_listens_reach_the_disk(tmp_path, synced):
    Scrobbler(tmp_path, enabled=lambda: True)._keep([{"payload": [{"listened_at": 1}]}])
    assert synced
    assert json.loads((tmp_path / "listenbrainz-pending.jsonl").read_text().strip()) == {"listened_at": 1}


def test_cover_cache_skips_the_disk_sync(tmp_path, synced):
    CoverCache(tmp_path)._store(tmp_path / "a.jpg", b"\xff\xd8\xff")
    assert (tmp_path / "a.jpg").read_bytes() == b"\xff\xd8\xff"
    assert synced == []  # browsing stays fast
