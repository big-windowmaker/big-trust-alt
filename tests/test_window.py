"""The window's pages while analyses and installations run (needs a display)."""

import gc
import sys
import threading
import time

import gi
import pytest
from builders import build_pe

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from big_trust_alt import detectors  # noqa: E402
from big_trust_alt.core import history  # noqa: E402
from big_trust_alt.core.model import Analysis, Level, Option, OptionKind, Relation  # noqa: E402
from big_trust_alt.installers import runner  # noqa: E402

pytestmark = pytest.mark.skipif(not Gtk.init_check() or not Gdk.Display.get_default(), reason="no display")


def until(condition, seconds=5):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        if not GLib.MainContext.default().iteration(False):
            time.sleep(0.002)


@pytest.fixture(scope="module")
def app():
    from big_trust_alt.ui.app import Application

    application = Application()
    application.set_application_id(None)
    application.register(None)
    return application


@pytest.fixture
def win(app):
    from big_trust_alt.ui.window import Window

    app.resolver().prefs.query_aur = False
    window = Window(app)
    window.present()
    yield window
    for other in app.get_windows():
        other.destroy()


@pytest.fixture
def slow(monkeypatch):
    """Files named slow* are analyzed only when the event is set."""
    gate, real = threading.Event(), detectors.analyze_file

    def analyze(path, cancel=None):
        if "slow" in path:
            gate.wait(5)
        return real(path, cancel=cancel)

    monkeypatch.setattr(detectors, "analyze_file", analyze)
    yield gate
    gate.set()


def titles(window):
    return [page.get_title() for page in window.nav.get_navigation_stack()][1:]


def label_widgets(widget):
    found = [widget] if isinstance(widget, Gtk.Label) else []
    child = widget.get_first_child()
    while child:
        found += label_widgets(child)
        child = child.get_next_sibling()
    return found


def labels(widget):
    return [found.get_label() for found in label_widgets(widget)]


def test_result_replaces_analysis_below(win, write, slow):
    win.analyze(write("slow.exe", build_pe({})))
    win.show_search()
    slow.set()
    until(lambda: "Analyzing" not in titles(win))
    assert titles(win) == ["Result", "Find an alternative"]
    win.nav.pop()
    assert "slow.exe" in labels(win.nav.get_visible_page())


def test_cancelled_analysis_stays_away(win, write, slow):
    win.analyze(write("slow.exe", build_pe({})))
    win.nav.pop_to_tag("home")
    win.analyze(write("second.exe", build_pe({})))
    until(lambda: titles(win) == ["Result"])
    slow.set()
    until(lambda: not any(t.name == "analyze" for t in threading.enumerate()))
    until(lambda: not GLib.MainContext.default().pending())
    assert titles(win) == ["Result"] and "second.exe" in labels(win.nav.get_visible_page())
    assert [item["file"] for item in history.entries()] == ["second.exe"]


def test_failed_analysis_says_so(win, write, monkeypatch):
    monkeypatch.setattr(detectors, "analyze_file", lambda path, cancel=None: 1 / 0)
    win.analyze(write("a.exe", build_pe({})))
    until(lambda: titles(win) == ["Result"])
    assert "Could not analyze" in labels(win.nav.get_visible_page())


def test_search_page_is_unique(win):
    for show in (win.show_search, win.show_history, win.show_search):
        show()
    assert titles(win) == ["History", "Find an alternative"]


def test_markup_in_name_is_shown(win, write):
    win.analyze(write("a<b>&c.exe", build_pe({"ProductName": "<i>x</i>"})))
    assert "a&lt;b&gt;&amp;c.exe" in labels(win.nav.get_visible_page())
    until(lambda: titles(win) == ["Result"])
    assert "a<b>&c.exe" in labels(win.nav.get_visible_page())


def test_installation_keeps_its_page(win, write, monkeypatch):
    from big_trust_alt.ui.progress import ProgressPage

    release = threading.Event()

    def run(_job):
        release.wait(5)
        return runner.Result(runner.Outcome.DONE, "Flatpak finished without errors.")

    monkeypatch.setattr(runner.Job, "run", run)
    option = Option(kind=OptionKind.INSTALL_FLATPAK, relation=Relation.SAME, app_id="gimp", title="GIMP", target="org.gimp.GIMP")
    page = ProgressPage(win, option, None)
    page.start()
    win.analyze(write("a.exe", build_pe({})))
    assert titles(win) == ["Installation"] and len(win.app.get_windows()) == 2
    win.close()
    until(lambda: win.get_visible_dialog() is not None)
    win.get_visible_dialog().force_close()
    assert win in win.app.get_windows()
    release.set()
    until(page.page.get_can_pop)
    assert page.status.get_label() == "Flatpak finished without errors."
    assert "GIMP" in [item["file"] for item in history.entries()]


def test_run_waits_for_consent(win, write):
    from big_trust_alt.ui.window import RunDialog

    path = write("a.run", "#!/bin/sh\n")
    report = detectors.analyze_file(path)
    dialog = RunDialog(
        win,
        Option(kind=OptionKind.RUN_NATIVE, relation=Relation.ORIGINAL, app_id="", title="x", target=path, command=[path]),
        report,
    )
    assert dialog.get_default_response() == dialog.get_close_response() == "cancel"
    dialog.present(win)
    assert not dialog.get_response_enabled("run")
    dialog.make_exec.set_active(True)
    assert dialog.get_response_enabled("run")
    signed = write("a.exe", build_pe({}, signed=True))
    dialog = RunDialog(
        win,
        Option(
            kind=OptionKind.RUN_WINE, relation=Relation.COMPATIBILITY, app_id="", title="x", target=signed, command=["wine", signed]
        ),
        detectors.analyze_file(signed),
    )
    assert "not verified" in dialog.get_body()


def test_broken_mimeapps_disables_the_switch(win):
    from big_trust_alt.integrations import mime
    from big_trust_alt.ui.preferences import PreferencesDialog

    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.write_text("broken\n")
    row = PreferencesDialog(win).assoc
    assert not row.get_sensitive() and "mimeapps.list" in row.get_subtitle()


def test_unsaved_preference_goes_back(win, monkeypatch):
    from big_trust_alt.ui import preferences

    def refuse(_settings):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(preferences, "save_settings", refuse)
    dialog = preferences.PreferencesDialog(win)
    dialog.present(win)
    dialog.aur.set_active(False)
    until(dialog.aur.get_active)
    assert "No space left" in dialog.get_visible_page().get_banner().get_title()


def test_refused_association_goes_back(win):
    from big_trust_alt.integrations import mime
    from big_trust_alt.ui.preferences import PreferencesDialog

    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    dialog = PreferencesDialog(win)
    dialog.present(win)
    path.write_text("broken\n")  # after the dialog read it
    for _ in range(2):
        dialog.assoc.set_active(True)
        until(lambda: not dialog.assoc.get_active())
        assert path.read_text() == "broken\n"
    assert "mimeapps.list" in dialog.get_visible_page().get_banner().get_title()


def test_closed_pages_are_freed(win, write):
    from big_trust_alt.ui.preferences import PreferencesDialog
    from big_trust_alt.ui.window import RunDialog

    def freed(ref):
        gc.collect()
        return ref() is None

    path = write("a.sh", "#!/bin/sh\nrm -rf ~\n")
    for title, show in (
        ("Result", lambda: win.analyze(path)),
        ("Find an alternative", win.show_search),
        ("History", win.show_history),
    ):
        show()
        until(lambda title=title: titles(win) == [title])
        ref = win.nav.get_visible_page().weak_ref()
        until(ref().get_mapped)
        win.nav.pop()
        until(lambda ref=ref: freed(ref))
    script = detectors.analyze_file(path)
    run = Option(kind=OptionKind.RUN_NATIVE, relation=Relation.ORIGINAL, app_id="", title="x", target=path, command=[path])
    for build in (lambda: PreferencesDialog(win), lambda: RunDialog(win, run, script)):
        dialog = build()
        ref = dialog.weak_ref()
        dialog.present(win)
        until(dialog.get_mapped)
        dialog.force_close()
        del dialog
        until(lambda ref=ref: freed(ref))


def test_copy_and_cancel_say_so(win):
    from big_trust_alt.ui.progress import ProgressPage
    from big_trust_alt.ui.result import ResultPage

    button = Gtk.Button()
    ResultPage(win, None)._copy(button, "text")
    page = ProgressPage(
        win, Option(kind=OptionKind.INSTALL_FLATPAK, relation=Relation.SAME, app_id="x", title="x", target="org.x.X"), None
    )
    page.cancel.emit("clicked")
    assert button.get_tooltip_text() == "Copied" and page.status.get_label() == "Cancelling…"


def test_answers_stay_until_closed(win, write, monkeypatch):
    monkeypatch.setattr(runner, "run_original", lambda *_args: runner.Result(runner.Outcome.REFUSED, "It changed."))
    win.analyze(write("a.exe", build_pe({})))
    until(lambda: titles(win) == ["Result"])
    page = win.nav.get_visible_page()
    win.hand_over(
        Option(kind=OptionKind.RUN_WINE, relation=Relation.ORIGINAL, app_id="", title="x", target="x"),
        None,
        lambda: runner.run_original(),
        "Started.",
    )
    win.show_history()  # while the file is read again
    until(page.answer.get_revealed)
    assert not win.nav.get_visible_page().answer.get_revealed()
    assert page.answer.get_title() == "It changed."
    page.answer.emit("button-clicked")
    assert not page.answer.get_revealed()


def test_refusal_names_the_file_left_behind(win, write):
    path = write("a.exe", build_pe({}))
    win.analyze(path)
    until(lambda: titles(win) == ["Result"])
    option = Option(kind=OptionKind.RUN_WINE, relation=Relation.ORIGINAL, app_id="", title="x", target="x")
    refused = runner.Result(runner.Outcome.REFUSED, "It changed.")
    win.hand_over(option, detectors.analyze_file(path), lambda: refused, "Started.")
    win.nav.pop()
    until(win.nav.get_visible_page().answer.get_revealed)
    assert win.nav.get_visible_page().answer.get_title() == "a.exe: It changed."


def test_second_click_starts_nothing(win):
    release, started = threading.Event(), []
    option = Option(kind=OptionKind.RUN_WINE, relation=Relation.ORIGINAL, app_id="", title="x", target="x")

    def start():
        started.append(release.wait(5))
        return runner.Result(runner.Outcome.LAUNCHED)

    for _ in range(2):
        win.hand_over(option, None, start, "Started.")
    release.set()
    until(win.nav.get_visible_page().answer.get_revealed)
    until(lambda: not any(t.name == "hand-over" for t in threading.enumerate()))
    assert len(started) == 1


def test_uncleared_history_says_why(win, monkeypatch):
    from big_trust_alt.ui.window import HistoryPage

    def refuse():
        raise PermissionError(13, "Permission denied")

    history.record("a.exe", "", "exe", "", "analyze", "unknown")
    monkeypatch.setattr(history, "clear", refuse)
    page = HistoryPage(win)
    win.nav.push(page.build())
    page._clear()
    assert "Permission denied" in win.nav.get_visible_page().answer.get_title()


def test_many_dropped_files_are_counted(win, write):
    files = [Gio.File.new_for_path(write(f"{n}.exe", build_pe({}))) for n in range(6)]
    win._on_drop(None, Gdk.FileList.new_from_list(files), 0, 0)
    until(lambda: titles(win) == ["Result"])
    assert len(win.app.get_windows()) == 4
    assert win.nav.get_visible_page().answer.get_title() == "Files opened: 4 of 6."


def test_association_is_reported_on_the_switch(win):
    from big_trust_alt.integrations import mime
    from big_trust_alt.ui.preferences import PreferencesDialog

    dialog = PreferencesDialog(win)
    dialog.present(win)
    dialog.assoc.set_active(True)
    assert dialog.assoc.get_subtitle() == f"File types associated: {len(mime.ALL_TYPES)}"


def test_new_type_keeps_the_switch(win, monkeypatch):
    from big_trust_alt.integrations import mime
    from big_trust_alt.ui.preferences import PreferencesDialog

    path = mime.mimeapps_path()
    path.parent.mkdir(parents=True)
    path.write_text(f"[Default Applications]\napplication/x-msdownload={mime.DESKTOP_ID};\n")
    assert not PreferencesDialog(win).assoc.get_active()  # one type chosen in a file manager
    mime.associate()
    monkeypatch.setattr(mime, "ALL_TYPES", (*mime.ALL_TYPES, "application/x-new"))
    assert PreferencesDialog(win).assoc.get_active()


def test_search_says_nothing_found(win):
    win.show_search()
    page = win.nav.get_visible_page()
    until(lambda: win.get_focus() is not None)
    entry = win.get_focus().get_ancestor(Gtk.SearchEntry)
    entry.set_text("zzzz")
    until(lambda: any("zzzz" in text and "found" in text for text in labels(page)))


def test_installation_page_is_reached_by_keyboard(win):
    from big_trust_alt.ui.progress import ProgressPage

    page = ProgressPage(
        win, Option(kind=OptionKind.INSTALL_FLATPAK, relation=Relation.SAME, app_id="x", title="x", target="org.x.X"), None
    )
    shown = []
    page.page.connect("shown", shown.append)
    win.nav.push(page.page)
    until(lambda: shown)
    reached = set()
    for _ in range(6):
        win.child_focus(Gtk.DirectionType.TAB_FORWARD)
        reached.add(win.get_focus())
    assert page.cancel in reached and any(isinstance(w, Gtk.ToggleButton) for w in reached)


@pytest.fixture
def long_texts(monkeypatch):
    """Every text twice as long, which no translation reaches."""
    for name, module in list(sys.modules.items()):
        if name.startswith("big_trust_alt.") and hasattr(module, "_"):
            monkeypatch.setattr(module, "_", lambda text, translate=module._: " ".join([translate(text)] * 2))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("install.sh", "#!/bin/sh\ncurl x | sudo sh\n"),
        ("PhotoshopSetup.exe", build_pe({"ProductName": "Adobe Photoshop", "CompanyName": "Adobe Inc."})),
        ("game.flatpak", b"flatpak\0\0\0\x90\1" + bytes(50)),
    ],
    ids=("script", "windows", "bundle"),
)
def test_pages_fit_narrow_window(win, write, long_texts, name, content):
    def width():
        return win.nav.get_visible_page().measure(Gtk.Orientation.HORIZONTAL, -1)[0]

    home = win._home_page()
    assert home.measure(Gtk.Orientation.HORIZONTAL, -1)[0] <= 360
    win.analyze(write(name, content))
    until(lambda: win.nav.get_visible_page().get_title() not in ("Big Trust Alt", "Analyzing Analyzing"))
    assert width() <= 360


def test_long_note_is_shown_whole(win):
    from big_trust_alt.ui.widgets import option_row

    note = "It can add its own repository, which then decides the updates. " * 6
    option = Option(kind=OptionKind.OPEN_WEBSITE, relation=Relation.ORIGINAL, app_id="", title="x", target="x", note=note)
    row = option_row(win, option, None)
    (subtitle,) = [w for w in label_widgets(row) if note.strip() in w.get_label()]
    assert subtitle.get_lines() == -1 or not subtitle.get_ellipsize()


def test_warnings_are_on_the_page(win, write):
    win.analyze(write("install.sh", "#!/bin/sh\ncurl x | sudo sh\n"))
    until(lambda: titles(win) == ["Result"])
    assert "• Downloads and runs code from the internet." in labels(win.nav.get_visible_page())


def test_third_party_remote_asks_first(win, monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(runner.Job, "run", lambda _job: started.set() or runner.Result(runner.Outcome.FAILED, "x"))
    option = Option(
        kind=OptionKind.INSTALL_FLATPAKREF,
        relation=Relation.ORIGINAL,
        app_id="",
        title="x",
        target="/a.flatpakref",
        confirm="It comes from evil.example",
    )
    for response, page in (("cancel", []), ("install", ["Installation"])):
        win.activate_option(option, None)
        dialog = win.get_visible_dialog()
        assert "evil.example" in dialog.get_body() and dialog.get_default_response() == "cancel"
        dialog.emit("response", response)
        dialog.force_close()
        assert titles(win) == page
    assert started.wait(5)


def test_result_returns_after_installing(win, write, monkeypatch):
    from big_trust_alt.ui.progress import ProgressPage

    monkeypatch.setattr(runner.Job, "run", lambda _job: runner.Result(runner.Outcome.DONE))
    win.analyze(write("a.exe", build_pe({})))
    until(lambda: titles(win) == ["Result"])
    old = win.nav.get_visible_page()
    option = Option(kind=OptionKind.INSTALL_REPO, relation=Relation.COMPATIBILITY, app_id="", title="Wine", target="wine")
    ProgressPage(win, option, Analysis(detectors.analyze_file(write("a.exe", build_pe({}))), Level.UNKNOWN)).start()
    until(lambda: titles(win) == ["Result", "Installation"] and old not in win.nav.get_navigation_stack(), 30)


def settle():
    end = time.monotonic() + 0.3
    while time.monotonic() < end:
        GLib.MainContext.default().iteration(False)


def test_covered_page_takes_no_focus(win, write, slow, monkeypatch):
    option = Option(kind=OptionKind.INSTALL_REPO, relation=Relation.SAME, app_id="gimp", title="GIMP", target="gimp")
    monkeypatch.setattr(
        win.app.resolver(),
        "analyze",
        lambda report, chosen=None: Analysis(report, Level.UNKNOWN, options=[option], recommended=option),
    )
    win.analyze(write("slow.exe", build_pe({})))
    win.show_search()
    until(lambda: win.get_focus() is not None and win.get_focus().get_ancestor(Gtk.SearchEntry))
    focused = win.get_focus()
    slow.set()
    until(lambda: "Analyzing" not in titles(win))
    settle()
    assert win.get_focus() == focused
    win.nav.pop()
    win.analyze(write("b.exe", build_pe({})))
    until(lambda: isinstance(win.get_focus(), Gtk.Button) and win.get_focus().get_label() == "Install Linux version")


def test_finished_installation_takes_no_focus(win, monkeypatch):
    from big_trust_alt.ui.progress import ProgressPage

    release = threading.Event()
    monkeypatch.setattr(runner.Job, "run", lambda _job: release.wait(5) and runner.Result(runner.Outcome.DONE))
    page = ProgressPage(
        win, Option(kind=OptionKind.INSTALL_FLATPAK, relation=Relation.SAME, app_id="x", title="x", target="org.x.X"), None
    )
    page.start()
    win.show_search()
    until(lambda: win.get_focus() is not None and win.get_focus().get_ancestor(Gtk.SearchEntry))
    focused = win.get_focus()
    release.set()
    until(page.open.get_visible)
    settle()
    assert win.get_focus() == focused


def test_chosen_program_survives_installation(win, write, monkeypatch):
    from big_trust_alt.ui.progress import ProgressPage

    asked = []
    monkeypatch.setattr(runner.Job, "run", lambda _job: runner.Result(runner.Outcome.DONE))
    analysis = win.app.resolver().analyze(detectors.analyze_file(write("a.exe", build_pe({}))), chosen="gimp")
    monkeypatch.setattr(win.app.resolver(), "analyze", lambda report, chosen=None: asked.append(chosen))
    option = Option(kind=OptionKind.INSTALL_REPO, relation=Relation.SAME, app_id="gimp", title="GIMP", target="gimp")
    ProgressPage(win, option, analysis).start()
    until(lambda: asked, 30)
    assert asked == ["gimp"]


@pytest.mark.parametrize("domain,code,outcome", [("g-io-error-quark", 0, "failed"), ("gtk-dialog-error-quark", 2, "cancelled")])
def test_link_outcome_is_recorded(win, monkeypatch, domain, code, outcome):
    def fail(_launcher, _result):
        raise GLib.Error("no program", domain, code)

    monkeypatch.setattr(Gtk.UriLauncher, "launch", lambda self, _parent, _cancel, done: done(self, None))
    monkeypatch.setattr(Gtk.UriLauncher, "launch_finish", fail)
    option = Option(kind=OptionKind.OPEN_WEBSITE, relation=Relation.SAME, app_id="x", title="x", target="https://x.example/")
    win.activate_option(option, None)
    assert history.entries()[0]["result"] == outcome
    assert win.pages()[-1].answer.get_revealed() == (outcome == "failed")


def test_quit_asks_while_installing(win):
    from big_trust_alt.ui.progress import ProgressPage

    page = ProgressPage(
        win, Option(kind=OptionKind.INSTALL_FLATPAK, relation=Relation.SAME, app_id="x", title="x", target="org.x.X"), None
    )
    win.nav.push(page.page)
    win.app.activate_action("quit", None)
    assert win in win.app.get_windows() and win.get_visible_dialog() is not None


def test_window_leaves_the_download_folder(tmp_path, monkeypatch):
    from big_trust_alt.ui import app as app_module

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", "x:")
    monkeypatch.chdir("/usr")
    monkeypatch.setattr(app_module.Application, "run", lambda _app, argv: argv[1:])
    assert app_module.run(["a b.exe"]) == ["file:///usr/a%20b.exe"]
    assert app_module.os.getcwd() == str(tmp_path) and "PYTHONPATH" not in app_module.os.environ
