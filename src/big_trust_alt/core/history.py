"""Decision history: what was analyzed and chosen. File names only, no paths."""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path

from .settings import load_settings, write_private

MAX_ENTRIES = 500
log = logging.getLogger(__name__)


def history_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "big-trust-alt" / "history.jsonl"


def record(name: str, sha256: str, file_format: str, app_id: str, action: str, result: str) -> None:
    """Add a line. The history is a convenience: failing to write it is reported, never raised."""
    if not load_settings()["keep_history"]:
        return
    item = {
        "time": int(time.time()),
        "file": os.path.basename(name)[:200],
        "sha256": sha256,
        "format": file_format,
        "app": app_id,
        "action": action,
        "result": result,
    }
    try:
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _locked(path.parent):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(item) + "\n")
            _trim(path)
    except OSError as exc:
        log.warning("history not written: %s", exc)


def entries() -> list[dict]:
    """Newest first. Lines that are not an entry are skipped."""
    try:
        lines = history_path().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    items = []
    for line in reversed(lines):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            items.append(item)
    return items


def clear() -> None:
    path = history_path()
    with contextlib.suppress(FileNotFoundError), _locked(path.parent):  # nothing was ever written
        path.unlink()


@contextlib.contextmanager
def _locked(folder: Path) -> Iterator[None]:
    """Keep other windows from writing. The lock is on the folder: _trim() replaces the file, and any lock on it."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _trim(path: Path) -> None:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) > MAX_ENTRIES:
        write_private(path, "\n".join(lines[-MAX_ENTRIES:]) + "\n")
