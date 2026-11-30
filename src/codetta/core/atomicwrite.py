"""Save a file so it's always either the old version or the new one, even after a power cut.

The new contents go to a temp file in the same folder, which is forced to disk and then
renamed over the old file. The folder is forced to disk too, so the rename itself can't be
lost. If anything fails, the temp file is removed and the old file is left as it was.
"""

from __future__ import annotations

import contextlib
import errno
import os
import tempfile
from pathlib import Path


def atomic_write(path: Path, data: str | bytes, *, private: bool = False, sync: bool = True) -> None:
    """Replace ``path`` with ``data`` (text is saved as UTF-8).

    ``private`` makes the file readable only by its owner (chmod 600). ``sync=False`` skips
    forcing it to disk, for caches that are quick to rebuild and written often.
    Raises ``OSError`` as before if the save fails.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
            if sync:
                f.flush()
                os.fsync(f.fileno())  # on disk before the swap, or a power cut can leave it empty
        if private:
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    if sync:
        fsync_dir(path.parent)  # and the new name too, so a power cut can't undo the swap


def rename_no_replace(src: Path, dst: Path) -> None:
    """Rename ``src`` to ``dst``, raising ``FileExistsError`` if something is already called ``dst``,
    even if it appeared a moment ago. A plain rename on Linux and macOS silently replaces it.

    A file is hard-linked to its new name, which fails if the name is taken. Where hard links
    aren't possible (exFAT, some network shares) and for folders, the name is claimed first with
    an empty placeholder that only this call can have made, and the rename replaces that.
    Raises ``OSError(EXDEV)`` like ``os.rename`` when ``dst`` is on another disk."""
    src, dst = Path(src), Path(dst)
    if os.name == "nt":
        os.rename(src, dst)  # Windows never replaces on rename
        return
    is_dir = src.is_dir() and not src.is_symlink()
    if not is_dir:
        try:
            os.link(src, dst, follow_symlinks=False)
        except FileExistsError:
            raise
        except OSError as exc:
            if exc.errno == errno.EXDEV:
                raise
        except NotImplementedError:  # links to links aren't supported here
            pass
        else:
            try:
                os.unlink(src)
            except OSError:
                os.unlink(dst)  # couldn't let go of the old name: put things back as they were
                raise
            return
        os.close(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    else:
        os.mkdir(dst)  # an empty folder can be renamed over; FileExistsError if the name is taken
    try:
        os.replace(src, dst)
    except BaseException:
        with contextlib.suppress(OSError):
            os.rmdir(dst) if is_dir else os.unlink(dst)
        raise


def fsync_dir(folder: Path) -> None:
    """Flush a folder's entries (a rename) to disk. Best effort: not every system or
    filesystem supports it (Windows, some network shares), and the data is already safe."""
    try:
        fd = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
