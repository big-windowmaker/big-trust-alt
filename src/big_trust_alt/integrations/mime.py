"""File associations through mimeapps.list (XDG), reversible.

The .desktop file declares every type Big Trust Alt analyzes, so it shows in
"Open with" everywhere. Which program opens a type by default is decided by
mimeapps.list: in the Big WindowMaker sessions big-wm puts Big Trust Alt
first (/etc/xdg/<session>-mimeapps.list). On other desktops `associate()`
puts it first in ~/.config/mimeapps.list, before the previous defaults, and
`dissociate()` takes it out.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

from gi.repository import GLib

from ..core.settings import load_settings, save_settings
from ..i18n import _

DESKTOP_ID = "io.github.big_windowmaker.BigTrustAlt.desktop"
WINDOWS_TYPES = (
    "application/x-ms-dos-executable",
    "application/x-msdownload",
    "application/vnd.microsoft.portable-executable",
    "application/x-msi",
    "application/msix",
    "application/appx",
    "application/x-bat",
    "application/x-powershell",
)
LINUX_TYPES = (
    "application/vnd.debian.binary-package",
    "application/x-deb",
    "application/x-rpm",
    "application/x-redhat-package-manager",
    "application/vnd.appimage",
    "application/x-iso9660-appimage",
    "application/x-executable",
    "application/x-shellscript",
    "application/java-archive",
    "application/x-java-archive",
    "application/vnd.flatpak.ref",
    "application/vnd.flatpak",
)
ALL_TYPES = WINDOWS_TYPES + LINUX_TYPES
SECTION = "Default Applications"
ADDED = "Added Associations"  # used by 0.1.0; cleaned up by dissociate()
ADDED_TYPES = (*LINUX_TYPES, "text/x-shellscript")


def mimeapps_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "mimeapps.list"


class AssociationError(Exception):
    """mimeapps.list cannot be read or written; the message is safe to show."""


def _read() -> GLib.KeyFile:
    """The file as GLib reads it, comments kept. One that GLib refuses is never rewritten."""
    apps = GLib.KeyFile()
    path = mimeapps_path()
    if not path.exists():
        return apps
    try:
        text = path.read_text(encoding="utf-8-sig")
        apps.load_from_bytes(GLib.Bytes.new(text.encode()), GLib.KeyFileFlags.KEEP_COMMENTS | GLib.KeyFileFlags.KEEP_TRANSLATIONS)
    except (GLib.Error, OSError, UnicodeDecodeError) as exc:
        raise AssociationError(
            _("{file} could not be read, so nothing was changed: {error}").format(file=path, error=getattr(exc, "message", exc))
        ) from None  # GLib.Error has the plain text there
    return apps


def _write(apps: GLib.KeyFile) -> None:
    path = Path(os.path.realpath(mimeapps_path()))  # it may be a link into a dotfiles folder
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(apps.to_data()[0])
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        except OSError:
            os.unlink(tmp)
            raise
    except OSError as exc:
        raise AssociationError(_("{file} could not be written: {error}").format(file=path, error=exc.strerror)) from None


def _value(apps: GLib.KeyFile, section: str, mime_type: str) -> str:
    try:
        return apps.get_value(section, mime_type)
    except GLib.Error:  # no such section or key
        return ""


def _others(value: str) -> str:
    """The programs of a list without this one."""
    return "".join(f"{x};" for x in value.split(";") if x.strip() not in ("", DESKTOP_ID))


def _is_ours(value: str) -> bool:
    return value.split(";")[0].strip() == DESKTOP_ID


def status() -> list[tuple[str, str, bool]]:
    apps = _read()
    out = []
    for mime_type in ALL_TYPES:
        value = _value(apps, SECTION, mime_type)
        out.append((mime_type, value.split(";")[0], _is_ours(value)))
    return out


def associate() -> list[str]:
    apps = _read()
    settings = load_settings()
    backup = dict(settings["mime_backup"])
    changed = []
    for mime_type in ALL_TYPES:
        current = _value(apps, SECTION, mime_type)
        if _is_ours(current):
            continue
        backup[mime_type] = _others(current)
        apps.set_value(SECTION, mime_type, f"{DESKTOP_ID};{backup[mime_type]}")
        changed.append(mime_type)
    if changed:
        save_settings({**settings, "mime_backup": backup})
        _write(apps)
    return changed


def dissociate() -> list[str]:
    apps = _read()
    settings = load_settings()
    backup = settings["mime_backup"]
    restored = []
    for section, mime_types in ((SECTION, ALL_TYPES), (ADDED, ADDED_TYPES)):
        for mime_type in mime_types:
            current = _value(apps, section, mime_type)
            if DESKTOP_ID not in (x.strip() for x in current.split(";")):
                continue
            rest = _others(current)
            if not rest and section == SECTION:  # 0.1.0 left the previous default only in the backup
                rest = _others(backup.get(mime_type, ""))
            if rest:
                apps.set_value(section, mime_type, rest)
            else:
                apps.remove_key(section, mime_type)
            if mime_type not in restored:
                restored.append(mime_type)
    if restored:
        _write(apps)
    with contextlib.suppress(OSError):  # the next associate() replaces what stays in the backup
        save_settings({**settings, "mime_backup": {}})
    return restored
