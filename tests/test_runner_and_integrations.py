import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from builders import build_appimage, build_pe, build_pkg

from big_trust_alt.core.model import Option, OptionKind, Relation
from big_trust_alt.detectors import analyze_file
from big_trust_alt.installers import runner
from big_trust_alt.security.fileinfo import verify_unchanged

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def launches(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "launch_detached", lambda cmd, cwd=None: calls.append(cmd))
    return calls


def _option(kind, path, command):
    return Option(kind=kind, relation=Relation.ORIGINAL, app_id="", title="x", target=path, command=command)


def test_changed_file_is_refused(write, launches):
    path = write("App.AppImage", build_appimage(), mode=0o755)
    report = analyze_file(path)
    with open(path, "ab") as fh:
        fh.write(b"tampered")
    assert not verify_unchanged(path, report.identity)
    result = runner.run_original(_option(OptionKind.RUN_NATIVE, path, [path]), report, True, False)
    assert result.outcome == runner.Outcome.REFUSED and not launches


def test_same_content_other_inode_refused(write, launches):
    path = write("App.AppImage", build_appimage(), mode=0o755)
    report = analyze_file(path)
    data = Path(path).read_bytes()
    os.unlink(path)
    with open(path, "wb") as fh:
        fh.write(data)
    result = runner.run_original(_option(OptionKind.RUN_NATIVE, path, [path]), report, True, False)
    assert result.outcome == runner.Outcome.REFUSED


def test_exec_bit_needs_consent(write, launches):
    path = write("App.AppImage", build_appimage(), mode=0o644)
    report = analyze_file(path)
    opt = _option(OptionKind.RUN_NATIVE, path, [path])
    assert runner.run_original(opt, report, False, False).outcome == runner.Outcome.REFUSED
    assert not os.stat(path).st_mode & 0o100
    # chmod changes ctime, not mtime/inode/content: still the analyzed file.
    assert runner.run_original(opt, report, True, False).outcome == runner.Outcome.LAUNCHED
    assert os.stat(path).st_mode & 0o100 and launches == [[path]]


def test_wine_command_is_an_argument_list(write, launches, monkeypatch):
    monkeypatch.setattr(runner.shutil, "which", lambda name: f"/usr/bin/{name}")
    path = write("a b;$(id).exe", build_pe({}))
    report = analyze_file(path)
    opt = _option(OptionKind.RUN_WINE, path, ["wine", path])
    assert runner.run_original(opt, report, False, False).outcome == runner.Outcome.LAUNCHED
    assert launches == [["wine", path]]


def test_missing_wine(write, launches, monkeypatch):
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    path = write("a.exe", build_pe({}))
    report = analyze_file(path)
    result = runner.run_original(_option(OptionKind.RUN_WINE, path, ["wine", path]), report, False, False)
    assert result.outcome == runner.Outcome.FAILED and not launches


@pytest.fixture
def stub(tmp_path, monkeypatch):
    """Put a shell script on PATH in place of a system tool."""
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    (tmp_path / "bin").mkdir()

    def add(name, script):
        path = tmp_path / "bin" / name
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o755)

    return add


def _install(kind, target="org.x.X", command=("flatpak", "install", "org.x.X")):
    return Option(kind=kind, relation=Relation.SAME, app_id="x", title="x", target=target, command=list(command))


INSTALLED = '[ "$1" = info ] && exit 0\n'
MISSING = '[ "$1" = info ] && exit 1\n'


@pytest.mark.parametrize(
    "script,outcome",
    [
        (INSTALLED + "echo done", "done"),
        (MISSING + "echo done", "failed"),
        (INSTALLED + "echo broken; exit 3", "failed"),
    ],
)
def test_flatpak_result_is_verified(stub, script, outcome):
    stub("flatpak", script)
    assert runner.Job(_install(OptionKind.INSTALL_FLATPAK)).run().outcome == outcome


@pytest.mark.parametrize("on_interrupt,outcome", [("exit 130", "cancelled"), ("exit 0", "done")])
def test_flatpak_job_cancel_reports_real_state(stub, on_interrupt, outcome):
    stub("flatpak", INSTALLED + f"trap '{on_interrupt}' INT\necho 'Installing 10%'\nwhile :; do sleep 0.05; done")
    lines = []
    job = runner.Job(_install(OptionKind.INSTALL_FLATPAK), on_line=lambda line: (lines.append(line), job.cancel()))
    assert job.run().outcome == outcome and lines[0] == "Installing 10%"


def test_early_cancel_interrupts(stub):
    stub("flatpak", MISSING + "exec sleep 5")  # a shell that waits for sleep can outlive the signal
    job = runner.Job(_install(OptionKind.INSTALL_FLATPAK))
    job.cancel()
    assert job.run().outcome == runner.Outcome.CANCELLED


@pytest.mark.parametrize(
    "code,query,outcome",
    [
        (0, "echo gimp 1.0-1", "done"),
        (0, "exit 1", "failed"),
        (0, "echo gimp 0.9-1", "failed"),
        (0, "echo other 1.0-1", "failed"),
        (1, "echo gimp 1.0-1", "failed"),
    ],
)
def test_package_file_install_is_verified(stub, write, code, query, outcome):
    stub("pamac-installer", f"exit {code}")
    stub("pacman", f'[ "$1" = -Qp ] && echo gimp 1.0-1 && exit\n{query}')
    path = write("gimp-1.0-1-x86_64.pkg.tar.xz", build_pkg("gimp"))
    option = _install(OptionKind.INSTALL_PACKAGE_FILE, path, ["pamac-installer", "--", path])
    assert runner.Job(option, analyze_file(path)).run().outcome == outcome


def test_package_pacman_reads_otherwise_is_refused(stub, write, tmp_path):
    stub("pamac-installer", f"touch {tmp_path / 'ran'}")
    stub("pacman", "echo evil 1.0-1")
    path = write("gimp-1.0-1-x86_64.pkg.tar.xz", build_pkg("gimp"))
    option = _install(OptionKind.INSTALL_PACKAGE_FILE, path, ["pamac-installer", "--", path])
    assert runner.Job(option, analyze_file(path)).run().outcome == runner.Outcome.REFUSED
    assert not (tmp_path / "ran").exists()


@pytest.mark.parametrize(
    "name,kind,tool",
    [
        ("a.pkg.tar.xz", OptionKind.INSTALL_PACKAGE_FILE, "pamac-installer"),
        ("a.flatpakref", OptionKind.INSTALL_FLATPAKREF, "flatpak"),
        ("a.deb", OptionKind.CONVERT_PACKAGE, "big-pkg-installer-gui"),
    ],
)
def test_replaced_package_is_refused(stub, write, tmp_path, name, kind, tool):
    stub(tool, f"touch {tmp_path / 'ran'}")
    path = write(name, build_pkg("gimp"))
    report = analyze_file(path)
    write(name, build_pkg("other"))
    option = _install(kind, path, [tool, path])
    if kind == OptionKind.CONVERT_PACKAGE:
        result = runner.open_converter(option, report)
    else:
        result = runner.Job(option, report).run()
    assert result.outcome == runner.Outcome.REFUSED and not (tmp_path / "ran").exists()


def test_same_size_and_time_is_refused(write, launches):
    path = write("a.sh", "#!/bin/sh\necho a\n", mode=0o755)
    report = analyze_file(path)
    before = os.stat(path)
    write("a.sh", "#!/bin/sh\necho b\n", mode=0o755)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    result = runner.run_original(_option(OptionKind.RUN_NATIVE, path, [path]), report, False, False)
    assert result.outcome == runner.Outcome.REFUSED and not launches


@pytest.mark.parametrize("inherited", ["", "/nonexistent:"])
def test_launcher_ignores_planted_modules(tmp_path, inherited):
    (tmp_path / "json.py").write_text("raise SystemExit('PLANTED')\n")
    env = dict(os.environ, BIG_TRUST_ALT_APPDIR=str(ROOT / "src"), PYTHONPATH=inherited)
    out = subprocess.run(
        [ROOT / "bin/big-trust-alt", "--search", "gimp", "--json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert out.returncode == 0 and "PLANTED" not in out.stderr


def _cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "big_trust_alt", *args, "--offline"],
        capture_output=True,
        check=False,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8"),
    )


@pytest.mark.parametrize("args", [(), ("--json",)])
def test_cli_prints_hostile_names(tmp_path, args):
    path = os.path.join(os.fsencode(tmp_path), b"caf\xe9\x1b]0;owned\x07.sh")
    with open(path, "wb") as fh:
        fh.write(b"#!/bin/sh\necho\n")
    out = _cli("--analyze", path, *args)
    assert out.returncode == 0, out.stderr
    assert b"\x1b" not in out.stdout and b"\xe9" not in out.stdout


def test_cli_json(write, tmp_path):
    path = write("SpotifySetup.exe", build_pe({"ProductName": "Spotify", "CompanyName": "Spotify Ltd"}))
    env = dict(os.environ, PYTHONPATH=str(os.path.join(os.path.dirname(__file__), "..", "src")))
    out = subprocess.run(
        [sys.executable, "-m", "big_trust_alt", "--analyze", path, "--json", "--offline"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert data["file"]["format"] == "exe" and data["level"] in ("confirmed", "probable", "unknown")
    missing = subprocess.run(
        [sys.executable, "-m", "big_trust_alt", "--analyze", str(tmp_path / "nope.exe")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert missing.returncode == 2 and "does not exist" in missing.stderr


@pytest.mark.parametrize("terminal", ['exec "$@"', 'exec sh -c "$*"'])
def test_hostile_file_name_in_terminal(stub, write, tmp_path, monkeypatch, terminal):
    """Terminals differ: some keep the arguments, some join them into a shell line."""
    screen = tmp_path / "screen"
    stub("term", f"exec > {screen}\n{terminal}")
    monkeypatch.setattr(runner, "find_terminal", lambda: ["term"])
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "bin"))
    out = tmp_path / "out"
    path = write("x 'y;touch PLANTED;.sh", f'#!/bin/sh\necho "$PWD|$0" > {out}.new; mv {out}.new {out}\n', mode=0o755)
    report = analyze_file(path)
    assert runner.run_original(_option(OptionKind.RUN_NATIVE, path, [path]), report, False, True).outcome == "launched"
    end = time.monotonic() + 5
    while not out.exists() and time.monotonic() < end:
        time.sleep(0.01)
    assert out.read_text() == f"{os.path.dirname(path)}|{path}\n"
    while "Press Enter" not in screen.read_text() and time.monotonic() < end:
        time.sleep(0.01)
    assert "Press Enter to close." in screen.read_text()
    assert not list(tmp_path.rglob("PLANTED")) and not list(tmp_path.rglob("big-trust-alt-*"))


def test_interrupted_program_keeps_the_terminal(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    command = runner._in_terminal([], ["sh", "-c", "echo up; exec sleep 30"], str(tmp_path))
    terminal = subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
    assert terminal.stdout.readline() == "up\n"
    os.killpg(terminal.pid, signal.SIGINT)
    assert "Press Enter to close." in terminal.communicate(timeout=5)[0]
