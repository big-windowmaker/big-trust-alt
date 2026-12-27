"""gettext setup and the language used for catalog texts."""

from __future__ import annotations

import gettext
import locale
import os
from pathlib import Path

DOMAIN = "big-trust-alt"
_BASE = Path(__file__).resolve().parents[2]  # the source tree, or PREFIX/share once installed


def _localedir() -> str:
    if os.environ.get("BIG_TRUST_ALT_LOCALEDIR"):
        return os.environ["BIG_TRUST_ALT_LOCALEDIR"]
    built = _BASE / "build" / "locale"
    return str(built if built.is_dir() else _BASE / "locale")


try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    pass
LOCALEDIR = _localedir()
_translation = gettext.translation(DOMAIN, LOCALEDIR, fallback=True)
_ = _translation.gettext


def bind_gtk() -> None:
    """Let GtkBuilder/libadwaita pick the same domain (called by the UI)."""
    try:
        locale.bindtextdomain(DOMAIN, LOCALEDIR)
        locale.textdomain(DOMAIN)
    except AttributeError:
        pass


def catalog_lang() -> str:
    """The language of the interface, so that both speak the same one."""
    return _translation.info().get("language", "")


def pick(texts: dict | None) -> str:
    """A text of the application catalog: its own translation, or the program's of the English one."""
    if not texts:
        return ""
    return texts.get(catalog_lang()) or _(texts["en"])
