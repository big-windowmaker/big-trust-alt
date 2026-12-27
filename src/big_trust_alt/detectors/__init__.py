"""Identify a file by its content. Never executes, extracts or modifies it."""

from __future__ import annotations

import lzma
import os
import platform as host_platform
import stat
import struct
import tarfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from compression import zstd

from ..core.model import FileReport, Platform, Severity
from ..database.normalize import KNOWN_SUFFIXES
from ..security import fileinfo
from . import archive, deb, elf, msi, pe, rpm, text

HEAD = 64 * 1024
PARSE_ERRORS = (
    ValueError,
    struct.error,
    OSError,
    EOFError,
    tarfile.TarError,
    zipfile.BadZipFile,
    lzma.LZMAError,
    zlib.error,
    ET.ParseError,
    LookupError,
    OverflowError,
    MemoryError,
    NotImplementedError,
    RuntimeError,
    zstd.ZstdError,
)

# Formats that the extension promises.
EXPECTED = {
    ".exe": {"exe", "dos"},
    ".msi": {"msi"},
    ".msix": {"msix"},
    ".appx": {"msix"},
    ".msixbundle": {"msix"},
    ".appxbundle": {"msix"},
    ".deb": {"deb"},
    ".rpm": {"rpm"},
    ".appimage": {"appimage"},
    ".jar": {"jar"},
    ".sh": {"script"},
    ".run": {"elf", "script", "makeself"},
    ".bin": {"elf", "script", "makeself"},
    ".flatpakref": {"flatpakref"},
    ".flatpak": {"flatpak"},
    ".bat": {"windows-script"},
    ".cmd": {"windows-script"},
    ".ps1": {"windows-script"},
    ".pkg.tar.zst": {"arch-package"},
    ".pkg.tar.xz": {"arch-package"},
    ".tar.gz": {"tarball", "arch-package"},
    ".tar.xz": {"tarball", "arch-package"},
    ".tar.zst": {"tarball", "arch-package"},
    ".tar.bz2": {"tarball"},
    ".tgz": {"tarball"},
    ".zip": {"zip", "jar", "msix"},
}
RUNNABLE = {
    "exe",
    "dos",
    "msi",
    "msix",
    "elf",
    "appimage",
    "script",
    "makeself",
    "windows-script",
    "jar",
    "deb",
    "rpm",
    "arch-package",
    "flatpakref",
    "flatpak",
}
_HOST_ARCH = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64", "i686": "x86"}.get(
    host_platform.machine().lower(), host_platform.machine()
)


def declared_extension(name: str) -> str:
    lower = name.lower()
    for suffix in sorted(set(EXPECTED) | set(KNOWN_SUFFIXES) | fileinfo.DOCUMENT_EXTS, key=len, reverse=True):
        if lower.endswith(suffix) and len(lower) > len(suffix):
            return suffix
    return os.path.splitext(lower)[1]


def analyze_file(path: str, cancel=None, hash_file: bool = True) -> FileReport:
    name = os.path.basename(path.rstrip("/")) or path
    report = FileReport(path=path, name=name, declared_extension=declared_extension(name))
    fileinfo.check_name(report)
    try:
        fd, st, target = fileinfo.open_regular(path)
    except fileinfo.FileAccessError as exc:
        report.error = exc.code
        return report
    try:
        report.path = os.path.realpath(path)
        report.symlink_target = target
        report.size = st.st_size
        report.executable_bit = bool(st.st_mode & stat.S_IXUSR)
        head = os.pread(fd, HEAD, 0)
        _sniff(fd, st.st_size, head, report)
        _check_extension(report)
        _check_architecture(report)
        report.origin_url, report.referrer_url = fileinfo.read_origin(report.path)
        if hash_file:
            try:
                report.identity = fileinfo.identity_of(fd, st, cancel)
            except fileinfo.FileAccessError as exc:
                report.error = exc.code
        if st.st_size == 0:
            report.add("empty-file", Severity.WARNING)
        if target:
            report.add("symlink", Severity.INFO, target)
        if _open_to_others(st) or _open_to_others(os.stat(os.path.dirname(report.path))):
            report.add("world-writable", Severity.WARNING)
    except OSError:  # a removed drive, a dropped network share
        report.error = "unreadable"
    finally:
        os.close(fd)
    return report


def _open_to_others(st: os.stat_result) -> bool:
    """Whether anyone may write a file, or replace what a folder holds. A drive mounted for this user is theirs."""
    sticky = stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX  # on a file the bit protects nothing
    return st.st_uid != os.getuid() and bool(st.st_mode & stat.S_IWOTH) and not sticky


def _sniff(fd: int, size: int, head: bytes, report: FileReport) -> None:
    try:
        if pe.is_pe(head):
            _pe(fd, size, report)
        elif msi.is_cfb(head):
            _msi(fd, size, report)
        elif elf.is_elf(head):
            _elf(fd, size, report)
        elif deb.is_deb(head):
            report.metadata.update(deb.parse(fd, size))
            report.format, report.platform = "deb", Platform.LINUX
            report.format_label = "Debian/Ubuntu package (.deb)"
            report.architecture = _pkg_arch(report.metadata.get("deb.Architecture", ""))
        elif rpm.is_rpm(head):
            report.metadata.update(rpm.parse(fd, size))
            report.format, report.platform = "rpm", Platform.LINUX
            report.format_label = "Fedora/openSUSE package (.rpm)"
            report.architecture = _pkg_arch(report.metadata.get("rpm.Arch", ""))
        elif archive.is_zip(head):
            _zip(fd, size, report)
        elif archive.is_tar(head):
            _tar(fd, size, report)
        elif (sample := text.decode(head)) is not None:
            _text(fd, size, head, sample, report)
        elif report.declared_extension == ".flatpak" and head.startswith(b"flatpak"):
            report.format, report.platform = "flatpak", Platform.LINUX
            report.format_label = "Flatpak bundle"
        else:
            report.format_label = "Unknown binary file"
    except PARSE_ERRORS as exc:
        report.add("damaged", Severity.WARNING, type(exc).__name__)
        if not report.format_label:
            report.format_label = "Damaged or unsupported file"


def _pe(fd: int, size: int, report: FileReport) -> None:
    meta = report.metadata
    meta.update(pe.parse(fd, size))
    report.format = "dos" if meta.get("pe.type") == "dos" else "exe"
    report.platform = Platform.WINDOWS
    report.architecture = meta.get("pe.machine", "x86")
    kind = meta.get("pe.installer")
    if meta.get("pe.type") == "dll":
        report.format_label = "Windows library (DLL)"
    elif kind:
        report.format_label = f"Windows installer ({kind})"
    else:
        report.format_label = "Windows program"
    if meta.get("pe.dotnet"):
        report.add("dotnet", Severity.INFO)
    if meta.get("pe.requested_level") == "requireAdministrator":
        report.add("requests-admin", Severity.INFO)
    if meta.get("pe.signature") != "present":
        report.add("unsigned", Severity.WARNING)
    else:
        report.add("signature-unverified", Severity.INFO)


def _msi(fd: int, size: int, report: FileReport) -> None:
    summary = msi.parse(fd, size)
    if summary is None:
        report.format, report.format_label = "ole-document", "Office/OLE document"
        return
    report.metadata.update(summary)
    report.format, report.platform = "msi", Platform.WINDOWS
    report.format_label = "Windows Installer package (MSI)"
    report.architecture = _pkg_arch(report.metadata.get("msi.Template", "").split(";", 1)[0])


def _elf(fd: int, size: int, report: FileReport) -> None:
    meta = report.metadata
    meta.update(elf.parse(fd, size))
    report.platform = Platform.LINUX
    report.architecture = meta.get("elf.machine", "")
    if "appimage.type" in meta:
        report.format, report.format_label = "appimage", "AppImage"
        if meta.get("appimage.signature") != "present":
            report.add("unsigned", Severity.INFO)
    else:
        report.format = "elf"
        report.format_label = "Linux program" if meta.get("elf.type") != "shared" else "Linux library or program"


def _zip(fd: int, size: int, report: FileReport) -> None:
    report.format, info = archive.parse_zip(fd, size)
    report.metadata.update(info)
    if report.format == "jar":
        report.platform, report.architecture = Platform.JAVA, "any"
        report.format_label = "Java application (.jar)"
        if info.get("jar.native_windows"):
            report.add("jar-windows-natives", Severity.INFO)
    elif report.format == "msix":
        report.platform = Platform.WINDOWS
        report.format_label = "Windows app package (MSIX/AppX)"
        report.architecture = _pkg_arch(info.get("msix.Architecture", ""))
    else:
        report.format_label = "ZIP archive"
        if info.get("zip.windows_programs"):
            report.add("contains-windows-programs", Severity.INFO, info["zip.windows_programs"])


def _tar(fd: int, size: int, report: FileReport) -> None:
    report.format, info = archive.parse_tar(fd, size, report.name)
    report.metadata.update(info)
    if report.format == "arch-package":
        report.platform = Platform.LINUX
        report.format_label = "Arch Linux package"
        report.architecture = _pkg_arch(info.get("pkg.arch", ""))
    else:
        report.format_label = "Compressed archive (tar)"


def _flatpakref(fd: int, size: int, report: FileReport) -> None:
    if size > text.MAX_FLATPAKREF:
        raise ValueError("flatpakref too large")
    report.metadata.update(text.parse_flatpakref(os.pread(fd, size, 0)))
    report.format, report.platform = "flatpakref", Platform.LINUX
    report.format_label = "Flatpak reference"
    # Flatpak adds both addresses as sources: the app's and its runtime's.
    for key in ("Url", "RuntimeRepo"):
        url = report.metadata.get(f"flatpakref.{key}", "")
        if url and not url.startswith(("https://dl.flathub.org/", "https://flathub.org/")):
            report.add("third-party-remote", Severity.WARNING, fileinfo.visible(fileinfo.host_of(url) or url))


def _text(fd: int, size: int, head: bytes, sample: str, report: FileReport) -> None:
    ext = report.declared_extension
    if ext == ".flatpakref" or sample.lstrip().startswith("[Flatpak Ref]"):
        _flatpakref(fd, size, report)
        return
    shown, hints = text.preview(sample)
    report.preview = shown
    interp = text.interpreter(head)
    is_script = ext in (".bat", ".cmd", ".ps1", ".sh") or bool(interp)
    if size > len(head) and is_script and not text.is_makeself(head):
        report.add("script-partly-read", Severity.WARNING, f"{len(head) // 1024} KiB")
    if ext in (".bat", ".cmd", ".ps1"):
        report.format, report.platform = "windows-script", Platform.WINDOWS
        report.format_label = "Windows PowerShell script" if ext == ".ps1" else "Windows batch script"
        return
    if interp or ext in (".sh", ".run", ".bin"):
        report.platform = Platform.LINUX
        if text.is_makeself(head):
            report.format, report.format_label = "makeself", "Self-extracting installer (shell)"
        else:
            report.format, report.format_label = "script", f"Script ({interp or 'sh'})"
        report.metadata["script.interpreter"] = interp or "sh"
        report.metadata["script.shebang"] = "yes" if interp else "no"
        for hint in hints:
            report.add(f"script-{hint}", Severity.WARNING)
        if "NVIDIA" in sample[:4096] and "driver" in sample[:4096].lower():
            report.metadata["script.vendor"] = "NVIDIA driver installer"
        return
    report.format, report.format_label = "text", "Text file"


def _pkg_arch(value: str) -> str:
    """The processor a package names, in this program's words; a name it does not know comes from the file."""
    value = value.lower()
    return {
        "amd64": "x86_64",
        "x86_64": "x86_64",
        "x64": "x86_64",
        "i386": "x86",
        "i686": "x86",
        "x86": "x86",
        "intel": "x86",
        "intel64": "ia64",
        "arm64": "aarch64",
        "aarch64": "aarch64",
        "armhf": "arm",
        "armv7h": "arm",
        "all": "any",
        "noarch": "any",
        "any": "any",
        "neutral": "any",
    }.get(value) or fileinfo.visible(value)[:20]


def _check_extension(report: FileReport) -> None:
    ext = report.declared_extension
    fmt = report.format
    if ext in fileinfo.DOCUMENT_EXTS and fmt in RUNNABLE:
        report.add("disguised-executable", Severity.DANGER, f"{ext} → {fmt}")
    elif ext in EXPECTED and fmt not in EXPECTED[ext]:
        report.add("extension-mismatch", Severity.WARNING, f"{ext} → {'?' if fmt == 'unknown' else fmt}")


def _check_architecture(report: FileReport) -> None:
    arch = report.architecture
    if not arch or arch == "any" or report.platform != Platform.LINUX:
        return
    if arch != _HOST_ARCH and not (_HOST_ARCH == "x86_64" and arch == "x86"):
        report.add("foreign-architecture", Severity.WARNING, f"{arch} ≠ {_HOST_ARCH}")
