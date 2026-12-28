"""Text formats: shell scripts, Windows scripts, .flatpakref, self-extracting installers."""

from __future__ import annotations

import codecs
import re

from ..security.fileinfo import visible

PREVIEW_LINES = 200
MAX_FLATPAKREF = 1 << 20
FLATPAKREF_KEYS = ("Name", "Branch", "Url", "RuntimeRepo", "Title", "IsRuntime", "Homepage", "SuggestRemoteName")
MAX_ADDRESS = 300
_WORD = re.compile(r"[^\s;&|()`\"']+|[\n;&|()`]")
_CONTROL = re.compile(rb"[\x00-\x08\x0e-\x1a\x1c-\x1f\x7f]")


def _deletes_recursively(text: str) -> bool:
    """`rm`, a recursive option, then the root, the home folder or a path below one of them."""
    in_rm = recursive = False
    for match in _WORD.finditer(text):
        word = match[0].lstrip("\\")
        if word == "rm" or word.endswith("/rm"):
            in_rm, recursive = True, False
        elif in_rm and word.startswith("-"):
            recursive = recursive or word == "--recursive" or bool(re.match(r"-[a-zA-Z]*[rR]", word))
        elif in_rm:
            if recursive and word.startswith(("/", "~", "$HOME", "${HOME")):
                return True
            in_rm = False
    return False


# Hints for the reader of a script: many installers need sudo or curl. The file chooses the
# text, so every repetition that could overlap the next one is possessive (`*+`, `++`).
RISKY = (
    (
        "download-and-run",
        re.compile(
            r"(curl|wget)(?:(?!curl|wget)[^\n|;])*+\|\s*+(sudo\s++(-[^\s|;]++\s++([^-\s|;][^\s|;]*+\s++)??)*?)?"
            r"((/usr)?(/bin/)?env\s++)?(/[^\s|;]*/)?(ba|z|da)?sh\b"
            r"|\b(ba|z|da)?sh\s++(-c\s++)?[\"']?[$<]\(\s*+(curl|wget)\b"
        ).search,
    ),
    ("privilege", re.compile(r"(^|[\s;&|(])(sudo|pkexec|doas|su\s+-c)\s").search),
    ("recursive-delete", _deletes_recursively),
    ("disk-write", re.compile(r"\b(dd\s+if=|mkfs(\.\w+)?\s|wipefs|fdisk|parted)\b").search),
    ("system-files", re.compile(r"(>|\btee\s++(?:(?:-a|--append)\s++)?)\s*+/(etc|usr|boot|lib)/").search),
    ("world-writable", re.compile(r"\bchmod\s+(-R\s+)?0?777\b").search),
    ("obfuscation", re.compile(r"(base64\s+(-d|--decode)|\beval\s+\"?\$\(|\\x[0-9a-f]{2}\\x[0-9a-f]{2})", re.IGNORECASE).search),
    ("persistence", re.compile(r"(crontab|systemctl\s+enable|/etc/rc\.local|\.bashrc|\.profile|autostart)").search),
    ("binary-payload", re.compile(r"^__ARCHIVE_BELOW__|^PAYLOAD:|MAKESELF", re.MULTILINE).search),
)
SHEBANG = re.compile(rb"^#!\s*(/\S+)(?:\s+(\S+))?")


def decode(sample: bytes) -> str | None:
    """The sample as text, or None for binary data: UTF-8, UTF-16 with a mark, or an 8-bit code page."""
    if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = sample.decode("utf-16", "replace")
        return None if "\0" in text or "\ufffd" in text[:-1] else text
    start = sample[:8192]
    if b"\0" in start:
        return None
    try:
        start.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multibyte sequence cut at the end of the sample is still UTF-8.
        if exc.start < len(start) - 4:
            return None if _CONTROL.search(start) else sample.decode("cp1252", "replace")
    return sample.decode("utf-8", "replace")


def interpreter(head: bytes) -> str:
    m = SHEBANG.match(head)
    if not m:
        return ""
    prog = m.group(1).decode("utf-8", "replace").rsplit("/", 1)[-1]
    if prog == "env" and m.group(2):
        prog = m.group(2).decode("utf-8", "replace")
    return visible(prog)[:40]


def preview(text: str) -> tuple[str, list[str]]:
    """The first lines, with control characters spelled out, and the codes of the hints found."""
    # The shell joins a line that ends in a backslash with the next one, but not in a comment.
    joined = text.replace("\\\n", "")
    lines = text.split("\n", PREVIEW_LINES)[:PREVIEW_LINES]
    shown = "\n".join(visible(line.removesuffix("\r"), keep="\t") for line in lines)
    return shown, [code for code, found in RISKY if found(text) or found(joined)]


def is_makeself(sample: bytes) -> bool:
    return b"Makeself" in sample[:16384] or b"MS_dd_Progress" in sample[:16384]


def parse_flatpakref(data: bytes) -> dict[str, str]:
    """Read the file with the parser Flatpak uses, so both see the same address."""
    from gi.repository import GLib

    section = "Flatpak Ref"
    ref = GLib.KeyFile()
    try:
        ref.load_from_bytes(GLib.Bytes.new(data), GLib.KeyFileFlags.NONE)
        if not ref.has_group(section):
            raise ValueError("not a flatpakref")
        present = set(ref.get_keys(section)[0])
        info = {f"flatpakref.{key}": ref.get_string(section, key).strip() for key in FLATPAKREF_KEYS if key in present}
    except GLib.Error as exc:
        raise ValueError(exc.message) from None
    # Cut short, "https://flathub.org:aaa…@evil.example/" would name another host.
    if any(len(info.get(f"flatpakref.{key}", "")) > MAX_ADDRESS for key in ("Url", "RuntimeRepo")):
        raise ValueError("address too long")
    return {key: value[:300] for key, value in info.items()}
