"""Carry out an Option chosen by the user.

* Package changes go through Pamac (pamac-installer shows the transaction
  and asks Polkit) or Flatpak (its system helper asks Polkit). Big Trust Alt
  itself never runs as root.
* Running the original file needs an explicit confirmation from the UI.
* Running, installing or converting a file is refused if it changed since it
  was analyzed.
* An installation is verified afterwards (pacman -Q / flatpak info).
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Callable

from ..core.model import FileReport, Option, OptionKind
from ..i18n import _
from ..security.fileinfo import verify_unchanged, visible

TERMINALS = (
    ("xdg-terminal-exec", []),
    ("big-wm-terminal", ["--"]),
    ("x-terminal-emulator", ["-e"]),
    ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]),
    ("gnome-terminal", ["--"]),
    ("kgx", ["--"]),
    ("foot", []),
    ("alacritty", ["-e"]),
    ("xterm", ["-e"]),
)
FILE_INSTALLS = (OptionKind.INSTALL_PACKAGE_FILE, OptionKind.INSTALL_FLATPAKREF)


class Outcome(StrEnum):
    DONE = "done"  # finished and verified
    LAUNCHED = "launched"  # handed to another program; we cannot verify the end
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUSED = "refused"  # safety check failed


@dataclass
class Result:
    outcome: Outcome
    message: str = ""


class Job:
    """One running installation. `on_line` is called from the thread that calls run()."""

    def __init__(self, option: Option, report: FileReport | None = None, on_line: Callable[[str], object] | None = None) -> None:
        self.option = option
        self.report = report
        self.on_line = on_line or (lambda _line: None)
        self._proc: subprocess.Popen | None = None
        self._cancelled = threading.Event()

    @property
    def cancellable(self) -> bool:
        return self.option.kind in (OptionKind.INSTALL_FLATPAK, OptionKind.INSTALL_FLATPAKREF)

    def cancel(self) -> None:
        self._cancelled.set()
        self._interrupt()

    def _interrupt(self) -> None:
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass

    def _stream(self, cmd: list[str]) -> int:
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        if self._cancelled.is_set():  # cancelled before there was a process to interrupt
            self._interrupt()
        assert self._proc.stdout is not None
        for raw in self._proc.stdout:
            line = raw.rstrip()
            if line:
                self.on_line(visible(line[-300:]))
        return self._proc.wait()

    def run(self) -> Result:
        kind = self.option.kind
        try:
            if kind in FILE_INSTALLS and not _unchanged(self.option, self.report):
                return Result(Outcome.REFUSED, _changed_text())
            if kind in (OptionKind.INSTALL_REPO, OptionKind.INSTALL_AUR, OptionKind.INSTALL_PACKAGE_FILE):
                return self._pamac()
            if kind in (OptionKind.INSTALL_FLATPAK, OptionKind.INSTALL_FLATPAKREF):
                return self._flatpak()
        except OSError as exc:
            return Result(Outcome.FAILED, str(exc))
        return Result(Outcome.FAILED, f"not a background job: {kind}")

    def _metadata(self, key: str) -> str:
        return self.report.metadata.get(key, "") if self.report else ""

    def _pamac(self) -> Result:
        if not shutil.which("pamac-installer"):
            return Result(Outcome.FAILED, _("Pamac is not installed."))
        name, version = self.option.target, ""
        if self.option.kind == OptionKind.INSTALL_PACKAGE_FILE:
            name, version = self._metadata("pkg.pkgname"), self._metadata("pkg.pkgver")
            # A file with several descriptions can show one package and install another: pacman says which it reads.
            if _pacman("-Qp", self.option.target) != [name, version]:
                return Result(Outcome.REFUSED, _("Pacman does not find the package shown here in this file."))
        self.on_line(_("Review the changes in the Pamac window…"))
        if self._stream(self.option.command) != 0:
            return Result(Outcome.FAILED, _("Pamac did not apply the changes (cancelled or failed)."))
        # pacman also answers with a package that provides the name.
        found = _pacman("-Q", name)
        if found[:1] == [name] and (not version or found[1:] == [version]):
            return Result(Outcome.DONE)
        return Result(Outcome.FAILED, _("Pamac finished, but the package is not installed."))

    def _flatpak(self) -> Result:
        if not shutil.which("flatpak"):
            return Result(Outcome.FAILED, _("Flatpak is not installed on this system."))
        code = self._stream(self.option.command)
        # The exit code speaks first: a cancel that arrives at the end does not undo an installation.
        if code == 0:
            app_id = self.option.target
            if self.option.kind == OptionKind.INSTALL_FLATPAKREF:
                app_id = self._metadata("flatpakref.Name")
            if not app_id:
                return Result(Outcome.DONE, _("Flatpak finished without errors."))
            if subprocess.run(["flatpak", "info", app_id], capture_output=True, check=False).returncode == 0:
                return Result(Outcome.DONE)
            return Result(Outcome.FAILED, _("Flatpak finished, but the app is not installed."))
        if self._cancelled.is_set():
            return Result(Outcome.CANCELLED, _("Installation cancelled. Flatpak removes partial downloads."))
        return Result(Outcome.FAILED, _("Flatpak reported an error (code {code}).").format(code=code))


def _pacman(query: str, target: str) -> list[str]:
    """The name and version pacman answers with; empty when it knows no such package."""
    proc = subprocess.run(["pacman", query, "--", target], capture_output=True, encoding="utf-8", errors="replace", check=False)
    return proc.stdout.split() if proc.returncode == 0 else []


def _unchanged(option: Option, report: FileReport | None) -> bool:
    identity = report.identity if report else None
    return identity is not None and verify_unchanged(option.target, identity)


def _changed_text() -> str:
    return _("The file changed after it was analyzed. Analyze it again.")


def launch_detached(cmd: list[str], cwd: str | None = None) -> None:
    """Start a program and leave it."""
    subprocess.Popen(
        cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
    )


def open_converter(option: Option, report: FileReport | None) -> Result:
    """Hand the analyzed .deb or .rpm to big-pkg-installer, after re-checking it."""
    if not _unchanged(option, report):
        return Result(Outcome.REFUSED, _changed_text())
    try:
        launch_detached(option.command)
    except OSError as exc:
        return Result(Outcome.FAILED, str(exc))
    return Result(Outcome.LAUNCHED)


def find_terminal() -> list[str]:
    for name, args in TERMINALS:
        if shutil.which(name):
            return [name, *args]
    return []


def _in_terminal(terminal: list[str], cmd: list[str], cwd: str) -> list[str]:
    """The command that opens `cmd` in a terminal, by a script that deletes itself.

    Some terminals join the arguments into a shell line, where a file name would run as code:
    the terminal gets only the path of the script, which has nothing to quote. The script
    waits at the end, since most terminals close with their command.
    """
    lines = (
        'rm -f -- "$0"',
        "trap : INT",  # Ctrl+C stops the program, not the wait
        f"cd -- {shlex.quote(cwd)} && {shlex.join(cmd)}",
        f"printf '\\n%s ' {shlex.quote(_('Press Enter to close.'))}",
        "read -r _",
    )
    fd, script = tempfile.mkstemp(prefix="big-trust-alt-", suffix=".sh", dir=os.environ.get("XDG_RUNTIME_DIR"))
    with os.fdopen(fd, "wb") as fh:
        fh.write(os.fsencode("\n".join(lines) + "\n"))
    return [*terminal, "sh", script]


def run_original(option: Option, report: FileReport | None, make_executable: bool, in_terminal: bool) -> Result:
    """Run the analyzed file itself (native, Wine, Bottles, Java), after re-checking it."""
    path = option.target
    if not _unchanged(option, report):
        return Result(Outcome.REFUSED, _changed_text())
    cmd = list(option.command)
    if cmd[0] == path:
        mode = os.stat(path).st_mode
        if not mode & stat.S_IXUSR:
            if not make_executable:
                return Result(Outcome.REFUSED, _("The file is not executable. Allow it to be run first."))
            os.chmod(path, mode | stat.S_IXUSR)
    elif not shutil.which(cmd[0]):
        return Result(Outcome.FAILED, _("{tool} is not installed.").format(tool=cmd[0]))
    terminal = find_terminal() if in_terminal else None
    if in_terminal and not terminal:
        return Result(Outcome.FAILED, _("No terminal emulator was found."))
    try:
        if terminal:
            launch_detached(_in_terminal(terminal, cmd, os.path.dirname(path)))
        else:
            launch_detached(cmd, cwd=os.path.dirname(path))
    except OSError as exc:
        return Result(Outcome.FAILED, str(exc))
    return Result(Outcome.LAUNCHED)
