"""Main window: the pages for home, search and history, and what an option does."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import Any

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..core import history
from ..core.messages import action_text, error_text, finding_text, history_text
from ..core.model import Analysis, FileReport, Level, Option, OptionKind, Relation, Severity
from ..i18n import _, pick
from ..security.fileinfo import visible
from .progress import ProgressPage
from .result import ResultPage
from .widgets import (
    RUN_KINDS,
    add_not_consulted,
    check_button,
    focus_shown,
    icon,
    in_background,
    label,
    launch_desktop,
    option_row,
    text_button,
)


MAX_DROPPED = 4  # each file opens a window


class Page(Adw.NavigationPage):
    """A page of the window, with room under its header for what an action answers."""

    def __init__(self, title: str, content: Gtk.Widget, header: Adw.HeaderBar) -> None:
        self.answer = Adw.Banner(use_markup=False, button_label=_("Close"))
        self.answer.connect("button-clicked", lambda banner: banner.set_revealed(False))
        view = Adw.ToolbarView(content=content)
        view.add_top_bar(header)
        view.add_top_bar(self.answer)
        super().__init__(title=title, child=view)

    def tell(self, text: str) -> None:
        self.answer.set_title(text)
        self.answer.set_revealed(True)


class Window(Adw.ApplicationWindow):
    def __init__(self, app) -> None:
        super().__init__(application=app, title="Big Trust Alt")
        self.app = app
        self._handing_over = False
        self.set_default_size(720, 720)
        self.set_size_request(360, 420)

        self.nav = Adw.NavigationView()
        self.set_content(self.nav)
        self.nav.add(self._home_page())

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_drop)
        drop.connect("enter", lambda *_: (self.add_css_class("drop-highlight"), Gdk.DragAction.COPY)[1])
        drop.connect("leave", lambda *_: self.remove_css_class("drop-highlight"))
        self.add_controller(drop)
        self.connect("close-request", self._on_close_request)

    def _installing(self) -> bool:
        return not all(page.get_can_pop() for page in self.pages())

    def _on_close_request(self, _window) -> bool:
        if not self._installing():
            return Gdk.EVENT_PROPAGATE
        dialog = Adw.AlertDialog(heading=_("Close during the installation?"), body=_("The installation may stop halfway."))
        dialog.add_response("stay", _("Keep open"))
        dialog.add_response("close", _("Close"))
        dialog.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("stay")
        dialog.set_close_response("stay")
        dialog.connect("response", lambda _dialog, response: self.destroy() if response == "close" else None)
        dialog.present(self)
        return Gdk.EVENT_STOP

    # shared chrome
    def make_page(
        self,
        title: str,
        content: Gtk.Widget,
        tag: str | None = None,
        scroll: bool = True,
        header_end: list[Gtk.Widget] | None = None,
    ) -> Page:
        header = Adw.HeaderBar()
        menu = Gio.Menu()
        section = Gio.Menu()
        section.append(_("Open file…"), "app.open")
        section.append(_("Find an alternative…"), "app.search")
        section.append(_("History"), "app.history")
        menu.append_section(None, section)
        section2 = Gio.Menu()
        section2.append(_("Preferences"), "app.preferences")
        section2.append(_("About Big Trust Alt"), "app.about")
        menu.append_section(None, section2)
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text=_("Main menu"), primary=True)
        header.pack_end(menu_button)
        for widget in header_end or ():
            header.pack_end(widget)
        if scroll:
            clamp = Adw.Clamp(maximum_size=680, tightening_threshold=480, child=content)
            content = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=clamp)
        page = Page(title, content, header)
        if tag:
            page.set_tag(tag)
        return page

    def tell(self, text: str, page: Page | None = None) -> None:
        """Say what an action did, on the page it was started from, until it is closed."""
        (page or self.nav.get_visible_page()).tell(text)
        self.announce(text, Gtk.AccessibleAnnouncementPriority.MEDIUM)

    # home
    def _home_page(self) -> Adw.NavigationPage:
        status = Adw.StatusPage(
            margin_start=16,
            margin_end=16,
            icon_name="io.github.big_windowmaker.BigTrustAlt",
            title=_("Open a downloaded program"),
            description=_(
                "Drop a file here or choose one. Big Trust Alt finds out what it is and "
                "the best way to use it on Linux. Nothing is run during the analysis."
            ),
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        box.append(text_button(_("Choose a file…"), "pill", "suggested-action", action_name="app.open"))
        box.append(text_button(_("Find a Linux alternative for a program"), "pill", action_name="app.search"))
        status.set_child(box)
        return self.make_page("Big Trust Alt", status, tag="home", scroll=False)

    def choose_file(self) -> None:
        dialog = Gtk.FileDialog(title=_("Choose a downloaded file"), modal=True)
        downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if downloads and os.path.isdir(downloads):
            dialog.set_initial_folder(Gio.File.new_for_path(downloads))

        def done(dlg, result):
            try:
                gfile = dlg.open_finish(result)
            except GLib.Error:
                return
            if gfile and gfile.get_path():
                self.analyze(gfile.get_path())

        dialog.open(self, None, done)

    def _on_drop(self, _target, value, _x, _y) -> bool:
        self.remove_css_class("drop-highlight")
        files = value.get_files() if value else []
        paths = [f.get_path() for f in files if f.get_path()]
        if not paths:
            self.tell(_("Only local files can be analyzed."))
            return False
        self.analyze(paths[0])
        if len(paths) > MAX_DROPPED:
            self.tell(_("Files opened: {n} of {total}.").format(n=MAX_DROPPED, total=len(paths)))
        for extra in paths[1:MAX_DROPPED]:
            self._analyze_in_new_window(extra)
        return True

    def pages(self) -> list[Adw.NavigationPage]:
        return list(self.nav.get_navigation_stack())

    # analysis
    def _analyze_in_new_window(self, path: str) -> None:
        win = Window(self.app)
        win.present()
        win.analyze(path)

    def analyze(self, path: str, chosen: str | None = None) -> None:
        if self._installing():
            self._analyze_in_new_window(path)
            return
        cancelled = threading.Event()
        name = visible(os.path.basename(path))
        status = Adw.StatusPage(
            title=_("Analyzing…"), description=GLib.markup_escape_text(name), child=Adw.Spinner(width_request=48, height_request=48)
        )
        cancel = text_button(_("Cancel"), "pill", halign=Gtk.Align.CENTER)
        cancel.connect("clicked", lambda *_: self.nav.pop_to_tag("home"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        box.append(status)
        box.append(cancel)
        page = self.make_page(_("Analyzing"), box, scroll=False)
        page.connect("unrealize", lambda *_: cancelled.set())  # cancelled, went back or closed the window
        self.nav.pop_to_tag("home")
        self.nav.push(page)

        def work() -> Analysis:
            from ..detectors import analyze_file

            return self.app.resolver().analyze(analyze_file(path, cancel=cancelled.is_set), chosen=chosen)

        def done(analysis: Analysis | None) -> None:
            pages = self.pages()
            if page not in pages:
                return
            if analysis is None:
                analysis = Analysis(FileReport(path=path, name=name, error="unexpected"), Level.UNKNOWN)
            shown = pages[pages.index(page)] = ResultPage(self, analysis).build()
            if page.answer.get_revealed():
                shown.tell(page.answer.get_title())
            self.nav.replace(pages)
            report = analysis.report
            if not report.error:
                history.record(
                    report.name,
                    report.identity.sha256 if report.identity else "",
                    report.format,
                    analysis.entry_id,
                    "analyze",
                    str(analysis.level),
                )

        in_background(work, done, "analyze")

    # actions
    def activate_option(self, option: Option, analysis: Analysis | None) -> None:
        """Carry out `option`; `analysis` is the result page it was chosen on, None on a search page."""
        from ..installers import runner

        report = analysis.report if analysis else None
        kind = option.kind
        if kind == OptionKind.OPEN_INSTALLED:
            if option.command[:2] == ["flatpak", "run"]:
                runner.launch_detached(option.command)
                ok = True
            else:
                ok = launch_desktop(self, option.target)
            self.tell(_("Opening {name}…").format(name=option.title) if ok else _("Could not open the program."))
            self.record(option, report, "launched" if ok else "failed")
        elif kind in (OptionKind.OPEN_WEBSITE, OptionKind.OPEN_STEAM):
            uri = option.target if kind == OptionKind.OPEN_WEBSITE else f"steam://store/{option.target}"
            Gtk.UriLauncher.new(uri).launch(self, None, None)
            self.record(option, report, "launched")
        elif kind == OptionKind.CONVERT_PACKAGE:
            self.hand_over(option, report, lambda: runner.open_converter(option, report), _("Opened in big-pkg-installer."))
        elif kind in RUN_KINDS:
            RunDialog(self, option, report).present(self)
        elif option.confirm:
            dialog = Adw.AlertDialog(heading=_("Install “{name}”?").format(name=option.title), body=option.confirm)
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("install", action_text(kind))
            dialog.set_response_appearance("install", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")
            dialog.connect(
                "response",
                lambda _dialog, response: ProgressPage(self, option, analysis).start() if response == "install" else None,
            )
            dialog.present(self)
        else:
            ProgressPage(self, option, analysis).start()

    def hand_over(self, option: Option, report: FileReport | None, start: Callable[[], Any], started: str) -> None:
        """Call start(), which hashes the whole file again before it hands it to another program."""
        if self._handing_over:  # a second click while a large file is read
            return
        self._handing_over = True
        page = self.nav.get_visible_page()

        def done(result) -> None:
            self._handing_over = False
            self.record(option, report, str(result.outcome) if result else "failed")
            if result is not None and result.outcome == "launched":
                self.tell(started, page)
                return
            problem = (result and result.message) or _("Could not run the file.")
            if page in self.pages():
                self.tell(problem, page)
            else:  # the person went back: what is on the screen may be about another file
                self.tell(f"{visible(report.name) if report else option.title}: {problem}")

        in_background(start, done, "hand-over")

    def record(self, option: Option, report: FileReport | None, result: str) -> None:
        history.record(
            report.name if report else option.title,
            report.identity.sha256 if report and report.identity else "",
            report.format if report else "",
            option.app_id,
            str(option.kind),
            result,
        )

    # other pages
    def _push_only(self, page: Adw.NavigationPage) -> None:
        """Push a page of which the window holds one: an older one in the stack goes away."""
        tag = page.get_tag()
        if self.nav.find_page(tag):
            self.nav.replace([p for p in self.pages() if p.get_tag() != tag] + [page])
        else:
            self.nav.push(page)

    def show_search(self) -> None:
        self._push_only(SearchPage(self).build())

    def show_history(self) -> None:
        self._push_only(HistoryPage(self).build())

    def show_preferences(self) -> None:
        from .preferences import PreferencesDialog

        PreferencesDialog(self).present(self)


class RunDialog(Adw.AlertDialog):
    """Explicit confirmation before running the original file."""

    def __init__(self, win: Window, option: Option, report: FileReport | None) -> None:
        windows = option.kind in (OptionKind.RUN_WINE, OptionKind.RUN_BOTTLES)
        body = [_("Programs run with your permissions: they can read and change your files.")]
        if windows:
            body.append(_("Wine is not a sandbox. Prefer the Linux options when there is one."))
        notes = [f for f in report.findings if f.severity != Severity.INFO or f.code == "signature-unverified"] if report else []
        if notes:
            body.append(_("Notes about this file:") + "\n" + "\n".join("• " + finding_text(f) for f in notes))
        super().__init__(
            heading=_("Run “{name}”?").format(name=visible(report.name if report else option.title)),
            body="\n\n".join(b for b in body if b.strip()),
        )
        self.win, self.option, self.report = win, option, report
        extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.make_exec = None
        if option.command[0] == option.target and report and not report.executable_bit:
            self.make_exec = check_button(_("Allow this file to run (mark as executable)"))
            extra.append(self.make_exec)
        self.terminal = check_button(_("Open in a terminal to see its messages"))
        self.terminal.set_active(bool(report and report.format in ("script", "makeself")))
        if option.kind != OptionKind.RUN_BOTTLES:
            extra.append(self.terminal)
        if report and report.identity:
            extra.append(label("SHA-256: " + report.identity.sha256, "caption", "dim-label", selectable=True))
        self.set_extra_child(extra)
        self.add_response("cancel", _("Cancel"))
        self.add_response("run", _("Run"))
        self.set_response_appearance("run", Adw.ResponseAppearance.DESTRUCTIVE)
        self.set_default_response("cancel")
        self.set_close_response("cancel")
        if self.make_exec:
            self.set_response_enabled("run", False)
            self.make_exec.connect("toggled", _consent)
        self.connect("response", self._on_response)

    def _on_response(self, _d, response) -> None:
        if response != "run":
            return
        from ..installers.runner import run_original

        make_executable = bool(self.make_exec and self.make_exec.get_active())
        in_terminal = self.terminal.get_active()
        self.win.hand_over(
            self.option, self.report, lambda: run_original(self.option, self.report, make_executable, in_terminal), _("Started.")
        )


def _consent(check: Gtk.CheckButton) -> None:
    check.get_ancestor(RunDialog).set_response_enabled("run", check.get_active())


class SearchPage:
    def __init__(self, win: Window) -> None:
        self.win = win

    def build(self) -> Adw.NavigationPage:
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16
        )
        self.entry = Gtk.SearchEntry(placeholder_text=_("A Windows program, e.g. Photoshop"))
        self.entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Find an alternative")])
        self.entry.connect("search-changed", self._changed)
        box.append(self.entry)
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results.add_css_class("boxed-list")
        box.append(self.results)
        self._changed(self.entry)
        GLib.idle_add(focus_shown, self.entry)
        return self.win.make_page(_("Find an alternative"), box, tag="search")

    def _changed(self, entry) -> None:
        text = entry.get_text().strip()
        hint = _("Nothing found for “{text}”.").format(text=text)
        if len(text) < 2:
            hint = _("Type a program name to see its Linux options.")
        self.results.set_placeholder(None)  # remove_all() takes the placeholder too
        self.results.remove_all()
        self.results.set_placeholder(label(hint, "dim-label", xalign=0.5))
        if len(text) < 2:
            return
        for item in self.win.app.resolver().search(text)[:12]:
            from ..resolvers.resolver import _icon_for

            row = Adw.ActionRow(
                title=GLib.markup_escape_text(item["name"]),
                subtitle=GLib.markup_escape_text(item.get("vendor", "")),
                activatable=True,
            )
            row.add_prefix(icon(_icon_for(item), 32))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _row, win=self.win, entry=item: _open_entry(win, entry))
            self.results.append(row)


def _open_entry(win: Window, entry: dict) -> None:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=24, margin_bottom=24, margin_start=16, margin_end=16)
    from ..resolvers.resolver import _icon_for

    box.append(icon(_icon_for(entry), 80))
    box.append(label(entry["name"], "hero-title", xalign=0.5))
    if entry.get("message"):
        box.append(label(pick(entry["message"]), xalign=0.5))
    spinner = Adw.Spinner(height_request=32)
    box.append(spinner)
    win.nav.push(win.make_page(entry["name"], box))

    def fill(result: tuple[list[Option], list[str]] | None) -> None:
        box.remove(spinner)
        if result is None:
            box.append(label(error_text("unexpected"), "dim-label", xalign=0.5))
            return
        options, unanswered = result
        add_not_consulted(box, unanswered)
        if not options:
            if not unanswered:
                box.append(label(_("No Linux option is known for this program yet."), "dim-label", xalign=0.5))
            return
        same = [o for o in options if o.relation == Relation.SAME]
        other = [o for o in options if o.relation != Relation.SAME]
        for title, items in ((_("Same program"), same), (_("Alternatives"), other)):
            if items:
                group = Adw.PreferencesGroup(title=title)
                for opt in items:
                    group.add(option_row(win, opt, None))
                box.append(group)
        if other and not same:
            box.append(
                label(
                    _("These are different programs with a similar purpose, not Linux versions of {name}.").format(
                        name=entry["name"]
                    ),
                    "dim-label",
                    "caption",
                )
            )

    in_background(lambda: win.app.resolver().entry_analysis(entry["id"]), fill, "options")


class HistoryPage:
    def __init__(self, win: Window) -> None:
        self.win = win

    def build(self) -> Adw.NavigationPage:
        self.box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16
        )
        clear = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=_("Clear history"))
        clear.connect("clicked", self._clear)
        self._fill()
        return self.win.make_page(_("History"), self.box, tag="history", header_end=[clear])

    def _fill(self) -> None:
        while (child := self.box.get_first_child()) is not None:
            self.box.remove(child)
        items = history.entries()
        if not items:
            self.box.append(
                Adw.StatusPage(
                    icon_name="document-open-recent-symbolic",
                    title=_("No history"),
                    description=_("Analyzed files and your choices appear here. Only file names are kept, never folders."),
                )
            )
            return
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        listbox.add_css_class("boxed-list")
        catalog = self.win.app.resolver().catalog
        for item in items[:200]:
            when = GLib.DateTime.new_from_unix_local(int(item.get("time", 0))).format("%x %H:%M")
            app = catalog.get(item.get("app", "")) if item.get("app") else None
            event = history_text(str(item.get("action", "")), str(item.get("result", "")))
            sub = " · ".join(x for x in (when, app["name"] if app else "", event) if x)
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(visible(str(item.get("file", "?")))), subtitle=GLib.markup_escape_text(sub)
            )
            listbox.append(row)
        self.box.append(listbox)

    def _clear(self, *_args) -> None:
        try:
            history.clear()
        except OSError as exc:
            self.win.tell(_("{file} could not be written: {error}").format(file=history.history_path(), error=exc.strerror))
            return
        self._fill()
        self.win.announce(_("History cleared"), Gtk.AccessibleAnnouncementPriority.MEDIUM)
