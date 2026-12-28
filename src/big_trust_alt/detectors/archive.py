"""Zip based (.jar, .msix, .appx) and tar based (.pkg.tar.*, tarballs) readers.

Only metadata members are read, with size limits; nothing is extracted to disk.
"""

from __future__ import annotations

import bz2
import contextlib
import gzip
import lzma
import os
import tarfile
import xml.etree.ElementTree as ET
import zipfile
from compression import zstd
from typing import IO, cast

from .compress import MAX_OUTPUT, Bounded

MAX_MEMBER = 1 << 20
MAX_READ = 16 << 20
HOW_TO_INSTALL = (
    "install.sh",
    "install",
    "configure",
    "makefile",
    "cmakelists.txt",
    "setup.py",
    "meson.build",
    "pkgbuild",
    "readme",
    "readme.md",
    "install.md",
)


class _FdFile:
    """Read-only file object over a file descriptor (no seek past EOF writes)."""

    def __init__(self, fd: int, size: int) -> None:
        self.fd, self.size, self.pos = fd, size, 0

    def read(self, n: int = -1) -> bytes:
        if n < 0:
            n = self.size - self.pos
        if n > MAX_READ:  # zipfile reads the whole list of members at once
            raise ValueError("read too large")
        data = os.pread(self.fd, max(0, min(n, self.size - self.pos)), self.pos)
        self.pos += len(data)
        return data

    def seek(self, offset: int, whence: int = 0) -> int:
        base = {0: 0, 1: self.pos, 2: self.size}[whence]
        self.pos = max(0, base + offset)
        return self.pos

    def tell(self) -> int:
        return self.pos

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True


def is_zip(head: bytes) -> bool:
    return head[:4] == b"PK\x03\x04"


def parse_zip(fd: int, size: int) -> tuple[str, dict[str, str]]:
    """Return (format, metadata) for jar/msix/appx/zip."""
    with zipfile.ZipFile(_FdFile(fd, size)) as zf:
        names = zf.namelist()
        lower = {n.lower(): n for n in names}
        if "appxmanifest.xml" in lower:
            return "msix", _appx(zf, lower["appxmanifest.xml"])
        if "appxmetadata/appxbundlemanifest.xml" in lower:
            return "msix", _appx(zf, lower["appxmetadata/appxbundlemanifest.xml"], bundle=True)
        if "meta-inf/manifest.mf" in lower and "androidmanifest.xml" not in lower:
            return "jar", _jar(zf, lower["meta-inf/manifest.mf"], names)
        exes = [n for n in names if n.lower().endswith((".exe", ".msi"))]
        info = {"zip.entries": str(len(names))}
        if exes:
            info["zip.windows_programs"] = ", ".join(os.path.basename(n) for n in exes[:5])
        return "zip", info


def _member(zf: zipfile.ZipFile, name: str) -> bytes:
    with zf.open(name) as fh:
        return fh.read(MAX_MEMBER)  # ZipFile.read() inflates everything, whatever the header declares


def _jar(zf, name, names) -> dict[str, str]:
    info = {}
    text = _member(zf, name).decode("utf-8", "replace")
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if (
            key
            in (
                "Main-Class",
                "Implementation-Title",
                "Implementation-Vendor",
                "Implementation-Version",
                "Bundle-Name",
                "Application-Name",
                "Created-By",
                "Launcher-Agent-Class",
            )
            and value.strip()
        ):
            info[f"jar.{key}"] = value.strip()[:200]
    info["jar.runnable"] = "yes" if "jar.Main-Class" in info else "no"
    if any(n.endswith(".dll") for n in names):
        info["jar.native_windows"] = "yes"
    return info


def _appx(zf, name, bundle: bool = False) -> dict[str, str]:
    raw = _member(zf, name)
    # The NUL refuses UTF-16, where the two markers below would not be found.
    if b"\0" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("manifest with DTD refused")
    root = ET.fromstring(raw)  # noqa: S314 - DTDs and entities are refused above; size is capped
    info = {"msix.bundle": "yes" if bundle else "no"}
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "Identity" and "msix.Name" not in info:
            info["msix.Name"] = el.get("Name", "")[:200]
            info["msix.Publisher"] = el.get("Publisher", "")[:300]
            info["msix.Version"] = el.get("Version", "")[:50]
            if architecture := el.get("ProcessorArchitecture"):
                info["msix.Architecture"] = architecture[:20]
        elif tag in ("DisplayName", "PublisherDisplayName") and el.text and f"msix.{tag}" not in info:
            info[f"msix.{tag}"] = el.text.strip()[:200]
    return {k: v for k, v in info.items() if v}


COMPRESSED = {b"\x1f\x8b": gzip.open, b"\xfd7zXZ\x00": lzma.open, b"\x28\xb5\x2f\xfd": zstd.open, b"BZh": bz2.open}


def is_tar(head: bytes) -> bool:
    return head.startswith(tuple(COMPRESSED)) or head[257:262] == b"ustar"


def _holds_tar(stream: IO[bytes]) -> bool:
    """Whether the data starts with a tar header, or with the zeros of an empty tar."""
    start = stream.read(tarfile.BLOCKSIZE)
    try:
        tarfile.TarInfo.frombuf(start, "utf-8", "surrogateescape")
    except tarfile.HeaderError:
        return len(start) == tarfile.BLOCKSIZE and not any(start)
    return True


def parse_tar(fd: int, size: int, name: str) -> tuple[str, dict[str, str]]:
    """Look at the first members of a (compressed) tar: Arch package, tarball, or one file that is no tar."""
    head = os.pread(fd, 8, 0)
    opener = next((opener for magic, opener in COMPRESSED.items() if head.startswith(magic)), contextlib.nullcontext)
    with opener(_FdFile(fd, size)) as stream:
        if not _holds_tar(cast(IO[bytes], stream)):
            return "compressed", {}
    info: dict[str, str] = {}
    members: list[str] = []
    budget = MAX_OUTPUT
    # The member sizes below do not count the long-name and pax headers, which tarfile reads whole.
    with (
        opener(_FdFile(fd, size)) as stream,
        tarfile.open(fileobj=cast(IO[bytes], Bounded(stream, MAX_OUTPUT + MAX_MEMBER)), mode="r|") as tar,
    ):
        for count, member in enumerate(tar):
            if count >= 400:
                info["tar.truncated"] = "yes"
                break
            budget -= member.size
            if budget < 0:
                info["tar.truncated"] = "yes"
                break
            members.append(member.name)
            if member.name == ".PKGINFO":
                if not member.isfile() or member.size > MAX_MEMBER:
                    raise ValueError("unusual .PKGINFO")
                text = cast(IO[bytes], tar.extractfile(member)).read().decode("utf-8", "replace")
                for line in text.splitlines():
                    key, _, value = line.partition(" = ")
                    if key in ("pkgname", "pkgver", "pkgdesc", "url", "arch", "packager") and value:
                        # Pacman could pick the other one: show one package but install another.
                        if f"pkg.{key}" in info:
                            raise ValueError(f"{key} given twice")
                        info[f"pkg.{key}"] = value.strip()[:300]
    if "pkg.pkgname" in info:
        return "arch-package", info
    info["tar.members"] = str(len(members))
    hints = [m for m in members if m.rsplit("/", 1)[-1].lower() in HOW_TO_INSTALL]
    if hints:
        info["tar.hints"] = ", ".join(sorted({h.rsplit("/", 1)[-1] for h in hints})[:6])
    desktop = [m for m in members if m.endswith(".desktop")]
    if desktop:
        info["tar.desktop"] = desktop[0].rsplit("/", 1)[-1][:120]
    if any(m.lower().endswith(".exe") for m in members):
        info["tar.windows_programs"] = "yes"
    return "tarball", info
