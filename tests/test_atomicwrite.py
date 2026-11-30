"""Tests for atomic_write: settings files survive failed saves and power cuts."""

import os
import stat

import pytest

import codetta.core.atomicwrite as atomicwrite_mod
from codetta.core.atomicwrite import atomic_write, fsync_dir


def _fail(*args, **kwargs):
    raise OSError(28, "No space left on device")


def test_writes_text_and_bytes(tmp_path):
    file = tmp_path / "settings.json"
    atomic_write(file, '{"a": "café"}')
    assert file.read_text(encoding="utf-8") == '{"a": "café"}'
    atomic_write(file, b"\x00\x01")
    assert file.read_bytes() == b"\x00\x01"
    assert os.listdir(tmp_path) == ["settings.json"]  # no temp file left


def test_creates_the_folder(tmp_path):
    file = tmp_path / "new" / "folder" / "settings.json"
    atomic_write(file, "{}")
    assert file.read_text() == "{}"


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_failed_save_keeps_old_file_and_leaves_no_temp_file(tmp_path, monkeypatch, step):
    file = tmp_path / "settings.json"
    file.write_text("old")
    monkeypatch.setattr(os, step, _fail)
    with pytest.raises(OSError, match="No space left"):
        atomic_write(file, "new")
    monkeypatch.undo()
    assert file.read_text() == "old"
    assert os.listdir(tmp_path) == ["settings.json"]


def test_interrupted_save_leaves_no_temp_file(tmp_path, monkeypatch):
    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        atomic_write(tmp_path / "settings.json", "new")
    monkeypatch.undo()
    assert os.listdir(tmp_path) == []


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_private_files_are_owner_only(tmp_path):
    file = tmp_path / "auth.json"
    atomic_write(file, "{}", private=True)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600


def test_forces_the_file_and_the_folder_to_disk(tmp_path, monkeypatch):
    synced = []
    real_fsync = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real_fsync(fd)))
    folders = []
    monkeypatch.setattr(atomicwrite_mod, "fsync_dir", folders.append)
    atomic_write(tmp_path / "settings.json", "{}")
    assert len(synced) == 1  # the file, before the rename
    assert folders == [tmp_path]  # then the folder, after it


def test_sync_off_skips_the_disk_sync(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "fsync", _fail)
    monkeypatch.setattr(atomicwrite_mod, "fsync_dir", _fail)
    atomic_write(tmp_path / "cover.json", "{}", sync=False)
    assert (tmp_path / "cover.json").read_text() == "{}"


def test_fsync_dir_is_best_effort(tmp_path, monkeypatch):
    fsync_dir(tmp_path / "missing")  # can't open it: no error
    monkeypatch.setattr(os, "fsync", _fail)
    fsync_dir(tmp_path)  # can't sync it: no error
