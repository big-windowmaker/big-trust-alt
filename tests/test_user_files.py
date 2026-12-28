"""Files of the user that the program writes: mimeapps.list, settings and history."""

import fcntl
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from big_trust_alt.core import history, settings
from big_trust_alt.integrations import mime

ROOT = Path(__file__).resolve().parent.parent


def test_mime_associate_and_restore(tmp_path):
    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.write_text(
        "[Default Applications]\napplication/x-msdownload=wine.desktop;\ntext/plain=kate.desktop;\n"
        "application/vnd.debian.binary-package=big-pkg-installer.desktop;\n"
        "[Added Associations]\napplication/x-rpm=rpmtoarch-gui.desktop;io.github.big_windowmaker.BigTrustAlt.desktop;\n"
        "text/x-shellscript=io.github.big_windowmaker.BigTrustAlt.desktop;\n"
    )
    changed = mime.associate()
    assert {
        "application/x-msdownload",
        "application/vnd.debian.binary-package",
        "application/x-rpm",
        "application/vnd.appimage",
        "application/x-shellscript",
    } <= set(changed)
    text = path.read_text()
    assert "application/x-msdownload=io.github.big_windowmaker.BigTrustAlt.desktop;" in text
    assert "application/vnd.debian.binary-package=io.github.big_windowmaker.BigTrustAlt.desktop;" in text
    assert "text/plain=kate.desktop;" in text
    assert mime.associate() == []  # idempotent
    mime.dissociate()
    text = path.read_text()
    assert "application/x-msdownload=wine.desktop;" in text
    assert "application/vnd.debian.binary-package=big-pkg-installer.desktop;" in text
    assert "application/x-rpm=rpmtoarch-gui.desktop;" in text  # 0.1.0 "Open with" entry cleaned up
    assert "BigTrustAlt" not in text
    assert "text/plain=kate.desktop;" in text


@pytest.mark.parametrize(
    "content",
    [
        b"[Default Applications]\ntext/plain=kate.desktop;\nnot a key\n",
        b"text/plain=kate.desktop;\n[Default Applications]\n",
        b"[Default Applications]\ntext/plain=caf\xe9.desktop;\n",
    ],
)
def test_unreadable_mimeapps_is_kept(content):
    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    with pytest.raises(mime.AssociationError):
        mime.associate()
    assert path.read_bytes() == content


def test_mimeapps_link_and_comments_kept(tmp_path):
    real = tmp_path / "dotfiles-mimeapps"
    real.write_text("# mine\n[Default Applications]\n# editor\ntext/plain=kate.desktop;\n")
    real.chmod(0o640)
    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.symlink_to(real)
    mime.associate()
    mime.dissociate()
    text = real.read_text()
    assert real.stat().st_mode & 0o777 == 0o640
    assert path.is_symlink() and "# mine" in text and "# editor" in text and "text/plain=kate.desktop;" in text


def test_dissociate_restores_latest_choice():
    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    for handler in ("wine.desktop", "bottles.desktop"):
        path.write_text(f"[Default Applications]\napplication/x-msdownload={handler};\n")
        mime.associate()
    mime.dissociate()
    assert "application/x-msdownload=bottles.desktop;" in path.read_text()


@pytest.mark.parametrize("settings_text", ["{", None])
def test_other_programs_survive_without_a_backup(settings_text):
    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.write_text("[Default Applications]\napplication/x-msdownload=wine.desktop;bottles.desktop;\n")
    mime.associate()
    stored = settings.config_dir() / "settings.json"
    if settings_text:
        stored.write_text(settings_text)
    else:
        stored.unlink()
    mime.dissociate()
    assert "application/x-msdownload=wine.desktop;bottles.desktop;\n" in path.read_text()
    assert mime.DESKTOP_ID not in path.read_text()


def test_defaults_replaced_by_the_first_version_return():
    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.write_text(f"[Default Applications]\napplication/x-msdownload={mime.DESKTOP_ID};\n")
    settings.save_settings({**settings.load_settings(), "mime_backup": {"application/x-msdownload": "wine.desktop"}})
    mime.dissociate()
    assert "application/x-msdownload=wine.desktop;" in path.read_text()


def test_restored_types_despite_full_disk(monkeypatch):
    mime.associate()

    def refuse(_settings):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mime, "save_settings", refuse)
    assert mime.dissociate() and not any(ours for _type, _current, ours in mime.status())


def test_desktop_file_declares_every_associated_type():
    desktop = ROOT / "data/desktop/io.github.big_windowmaker.BigTrustAlt.desktop.in"
    line = next(x for x in desktop.read_text().splitlines() if x.startswith("MimeType="))
    assert set(line[9:].strip(";").split(";")) == set(mime.ALL_TYPES)


def test_history_keeps_names_only(tmp_path):
    history.record("/home/someone/Downloads/ChromeSetup.exe", "ab" * 32, "exe", "google-chrome", "analyze", "probable")
    items = history.entries()
    assert items[0]["file"] == "ChromeSetup.exe"
    raw = history.history_path().read_text()
    assert "/home/" not in raw
    assert oct(history.history_path().stat().st_mode & 0o777) == "0o600"
    history.clear()
    assert history.entries() == []


def test_history_survives_bad_files(caplog):
    path = history.history_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(b'\xff\n[1]\nnot json\n{"file": "a.exe"}\n')
    history.record("caf\udce9.sh", "", "script", "", "analyze", "unknown")
    assert [item["file"] for item in history.entries()] == ["caf\udce9.sh", "a.exe"]
    path.unlink()
    path.mkdir()  # cannot be written
    history.record("b.exe", "", "exe", "", "analyze", "unknown")
    assert "history not written" in caplog.text


def test_history_clear_waits_for_writers():
    history.clear()  # nothing written yet
    history.record("a.exe", "", "exe", "", "analyze", "x")
    folder = os.open(history.history_path().parent, os.O_RDONLY)
    fcntl.flock(folder, fcntl.LOCK_EX)
    clearing = threading.Thread(target=history.clear)
    clearing.start()
    clearing.join(0.2)
    waited = history.entries()
    os.close(folder)
    clearing.join(5)
    assert waited and not history.entries()


def test_history_opt_out_and_limit(monkeypatch):
    monkeypatch.setattr(history, "MAX_ENTRIES", 3)
    for n in range(5):
        history.record(f"{n}.exe", "", "exe", "", "analyze", "unknown")
    assert [item["file"] for item in history.entries()] == ["4.exe", "3.exe", "2.exe"]
    settings.save_settings({**settings.load_settings(), "keep_history": False})
    history.record("5.exe", "", "exe", "", "analyze", "unknown")
    assert history.entries()[0]["file"] == "4.exe"


def test_settings_of_wrong_type_are_ignored():
    path = settings.config_dir() / "settings.json"
    settings.save_settings({**settings.DEFAULTS, "show_aur": False})
    assert settings.load_settings()["show_aur"] is False and oct(path.stat().st_mode & 0o777) == "0o600"
    path.write_text('{"show_aur": "no", "mime_backup": [], "other": 1}')
    assert settings.load_settings() == settings.DEFAULTS


def test_history_trimmed_by_many_processes(tmp_path):
    """Each writer trims the file: without a lock, one replaces it while the other appends."""
    history.history_path().parent.mkdir(parents=True)
    history.history_path().write_text('{"file": "old"}\n' * history.MAX_ENTRIES)
    code = "from big_trust_alt.core import history\nfor n in range(60): history.record(f'{n}.exe', '', 'exe', '', 'analyze', 'x')"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    writers = [subprocess.Popen([sys.executable, "-c", code], env=env) for _ in range(4)]
    assert [writer.wait(30) for writer in writers] == [0] * 4
    assert sum(item["file"] != "old" for item in history.entries()) == 240
