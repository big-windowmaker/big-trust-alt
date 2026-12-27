"""Main window: home, analysis result, progress, search and history pages."""

from __future__ import annotations

import os
import threading
import traceback
from collections.abc import Callable
from typing import Any

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from ..core import history
from ..core.messages import (PROVIDER_NAMES, action_text, error_text, finding_text,
                             format_text, history_text, level_text, reason_text, relation_text)
from ..core.model import Analysis, FileReport, Level, Option, OptionKind, Platform, Relation, Severity
from ..i18n import _, pick
from ..security.fileinfo import host_of, visible

RELATION_CLASS = {
    Relation.SAME: "same", Relation.SUCCESSOR: "alt", Relation.ALTERNATIVE: "alt",
    Relation.WEB: "alt", Relation.LAUNCHER: "alt", Relation.COMPATIBILITY: "compat",
    Relation.ORIGINAL: "original",
}
KIND_ICON = {
    OptionKind.OPEN_INSTALLED: "media-playback-start-symbolic",
    OptionKind.INSTALL_REPO: "system-software-install-symbolic",
    OptionKind.INSTALL_FLATPAK: "system-software-install-symbolic",
    OptionKind.INSTALL_AUR: "system-software-install-symbolic",
    OptionKind.INSTALL_PACKAGE_FILE: "system-software-install-symbolic",
    OptionKind.CONVERT_PACKAGE: "package-x-generic-symbolic",
    OptionKind.INSTALL_FLATPAKREF: "system-software-install-symbolic",
    OptionKind.OPEN_WEBSITE: "web-browser-symbolic",
    OptionKind.OPEN_STEAM: "input-gaming-symbolic",
    OptionKind.RUN_WINE: "application-x-executable-symbolic",
    OptionKind.RUN_BOTTLES: "application-x-executable-symbolic",
    OptionKind.RUN_NATIVE: "application-x-executable-symbolic",
    OptionKind.RUN_JAVA: "application-x-executable-symbolic",
}
FORMAT_ICON = {"exe": "application-x-ms-dos-executable", "msi": "application-x-msi",
               "deb": "application-vnd.debian.binary-package", "rpm": "application-x-rpm",
               "appimage": "application-x-executable", "jar": "application-x-java-archive",
               "script": "text-x-script", "arch-package": "package-x-generic"}
RUN_KINDS = {OptionKind.RUN_WINE, OptionKind.RUN_BOTTLES, OptionKind.RUN_NATIVE, OptionKind.RUN_JAVA}


def _label(text: str, *classes: str, wrap: bool = True, xalign: float = 0, selectable: bool = False) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=xalign, wrap=wrap, selectable=selectable)
    label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if xalign == 0.5:
        label.set_justify(Gtk.Justification.CENTER)
    for css in classes:
        label.add_css_class(css)
    return label


def _check(text: str) -> Gtk.CheckButton:
    """A check button whose text wraps, which Gtk.CheckButton's own label does not."""
    button = Gtk.CheckButton(child=_label(text))
    button.update_property([Gtk.AccessibleProperty.LABEL], [text])
    return button


def _badge(text: str, css: str) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class("badge")
    label.add_css_class(css)
    label.set_valign(Gtk.Align.CENTER)
    return label


def _icon(name: str, size: int, fallback: str = "application-x-executable") -> Gtk.Image:
    display = Gdk.Display.get_default()
    theme = Gtk.IconTheme.get_for_display(display) if display else None
    chosen = name if name and theme and theme.has_icon(name) else fallback
    image = Gtk.Image.new_from_icon_name(chosen)
    image.set_pixel_size(size)
    image.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
    return image


def _in_background(work: Callable[[], Any], done: Callable[[Any], None], name: str) -> None:
    """Run work() in a thread and hand its result to done() on the main loop: None when work() raised."""
    def deliver(result) -> bool:
        done(result)
        return GLib.SOURCE_REMOVE

    def run() -> None:
        result = None
        try:
            result = work()
        except Exception:  # noqa: BLE001 - whatever failed, the page that waits has to say so
            traceback.print_exc()
        GLib.idle_add(deliver, result)

    threading.Thread(target=run, daemon=True, name=name).start()


def _launch_desktop(win: Gtk.Window, desktop_id: str) -> bool:
    try:
        info = Gio.DesktopAppInfo.new(desktop_id)
        return bool(info and info.launch([], win.get_display().get_app_launch_context()))
    except (GLib.Error, TypeError):  # PyGObject raises TypeError for an id that is not installed
        return False


def _option_row(win: Window, opt: Option, report: FileReport | None) -> Adw.ActionRow:
    subtitle = " · ".join(x for x in (relation_text(opt.relation), opt.source_label) if x)
    if not opt.available:
        subtitle += "\n" + opt.unavailable_reason
    elif opt.note:
        subtitle += "\n" + opt.note
    row = Adw.ActionRow(title=GLib.markup_escape_text(opt.title), subtitle=GLib.markup_escape_text(subtitle),
                        subtitle_lines=4)
    row.add_prefix(_icon(opt.icon, 32, KIND_ICON[opt.kind]))
    if opt.experimental:
        row.add_suffix(_badge(_("Experimental"), "compat"))
    button = Gtk.Button(label=action_text(opt.kind), valign=Gtk.Align.CENTER, sensitive=opt.available)
    button.connect("clicked", lambda *_: win.activate_option(opt, report))
    button.update_property([Gtk.AccessibleProperty.LABEL], [f"{action_text(opt.kind)} {opt.title}"])
    row.add_suffix(button)
    row.set_activatable_widget(button)
    return row


def _add_not_consulted(box: Gtk.Box, providers: list[str]) -> None:
    if providers:
        names = ", ".join(PROVIDER_NAMES.get(p, p) for p in providers)
        box.append(_label(_("Not consulted (offline or unavailable): {names}").format(names=names),
                          "dim-label", "caption"))


class Window(Adw.ApplicationWindow):
    def __init__(self, app) -> None:
        super().__init__(application=app, title="Big Trust Alt")
        self.app = app
        self._handing_over = False
        self.set_default_size(720, 720)
        self.set_size_request(360, 420)

        self.toasts = Adw.ToastOverlay()
        self.nav = Adw.NavigationView()
        self.toasts.set_child(self.nav)
        self.set_content(self.toasts)
        self.nav.add(self._home_page())

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_drop)
        drop.connect("enter", lambda *_: (self.add_css_class("drop-highlight"), Gdk.DragAction.COPY)[1])
        drop.connect("leave", lambda *_: self.remove_css_class("drop-highlight"))
        self.add_controller(drop)
        self.connect("close-request", self._on_close_request)

    def _installing(self) -> bool:
        return not all(page.get_can_pop() for page in self._pages())

    def _on_close_request(self, _window) -> bool:
        if not self._installing():
            return Gdk.EVENT_PROPAGATE
        dialog = Adw.AlertDialog(heading=_("Close during the installation?"),
                                 body=_("The installation may stop halfway."))
        dialog.add_response("stay", _("Keep open"))
        dialog.add_response("close", _("Close"))
        dialog.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("stay")
        dialog.set_close_response("stay")
        dialog.connect("response", lambda _dialog, response: self.destroy() if response == "close" else None)
        dialog.present(self)
        return Gdk.EVENT_STOP

    # -- shared chrome --------------------------------------------------------
    def _page(self, title: str, content: Gtk.Widget, tag: str | None = None, scroll: bool = True,
              header_end: list[Gtk.Widget] | None = None) -> Adw.NavigationPage:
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
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                     tooltip_text=_("Main menu"), primary=True)
        header.pack_end(menu_button)
        for widget in header_end or ():
            header.pack_end(widget)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        if scroll:
            clamp = Adw.Clamp(maximum_size=680, tightening_threshold=480, child=content)
            scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True,
                                          child=clamp)
            view.set_content(scroller)
        else:
            view.set_content(content)
        return Adw.NavigationPage(title=title, tag=tag, child=view)

    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=text, timeout=4, use_markup=False))

    # -- home -------------------------------------------------------------------
    def _home_page(self) -> Adw.NavigationPage:
        status = Adw.StatusPage(
            icon_name="io.github.big_windowmaker.BigTrustAlt",
            title=_("Open a downloaded program"),
            description=_("Drop a file here or choose one. Big Trust Alt finds out what it is and "
                          "the best way to use it on Linux. Nothing is run during the analysis."),
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        choose = Gtk.Button(label=_("Choose a file…"), action_name="app.open")
        choose.add_css_class("pill")
        choose.add_css_class("suggested-action")
        search = Gtk.Button(label=_("Find a Linux alternative for a program"), action_name="app.search")
        search.add_css_class("pill")
        box.append(choose)
        box.append(search)
        status.set_child(box)
        return self._page("Big Trust Alt", status, tag="home", scroll=False)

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
            self.toast(_("Only local files can be analyzed."))
            return False
        self.analyze(paths[0])
        for extra in paths[1:4]:
            self._analyze_in_new_window(extra)
        return True

    def _pages(self) -> list[Adw.NavigationPage]:
        return list(self.nav.get_navigation_stack())

    # -- analysis -------------------------------------------------------------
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
        status = Adw.StatusPage(title=_("Analyzing…"), description=GLib.markup_escape_text(name),
                                child=Adw.Spinner(width_request=48, height_request=48))
        cancel = Gtk.Button(label=_("Cancel"), halign=Gtk.Align.CENTER)
        cancel.add_css_class("pill")
        cancel.connect("clicked", lambda *_: self.nav.pop_to_tag("home"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        box.append(status)
        box.append(cancel)
        page = self._page(_("Analyzing"), box, scroll=False)
        page.connect("unrealize", lambda *_: cancelled.set())  # cancelled, went back or closed the window
        self.nav.pop_to_tag("home")
        self.nav.push(page)

        def work() -> Analysis:
            from ..detectors import analyze_file
            return self.app.resolver().analyze(analyze_file(path, cancel=cancelled.is_set), chosen=chosen)

        def done(analysis: Analysis | None) -> None:
            pages = self._pages()
            if page not in pages:
                return
            if analysis is None:
                analysis = Analysis(FileReport(path=path, name=name, error="unexpected"), Level.UNKNOWN)
            pages[pages.index(page)] = ResultPage(self, analysis).build()
            self.nav.replace(pages)
            report = analysis.report
            if not report.error:
                history.record(report.name, report.identity.sha256 if report.identity else "",
                               report.format, analysis.entry_id, "analyze", str(analysis.level))

        _in_background(work, done, "analyze")

    # -- actions ------------------------------------------------------------------
    def activate_option(self, option: Option, report: FileReport | None) -> None:
        """Carry out `option`; `report` is the file of the page it was chosen on, None on a search page."""
        from ..installers import runner
        kind = option.kind
        if kind == OptionKind.OPEN_INSTALLED:
            if option.command[:2] == ["flatpak", "run"]:
                runner.launch_detached(option.command)
                ok = True
            else:
                ok = _launch_desktop(self, option.target)
            self.toast(_("Opening {name}…").format(name=option.title) if ok else _("Could not open the program."))
            self.record(option, report, "launched" if ok else "failed")
        elif kind in (OptionKind.OPEN_WEBSITE, OptionKind.OPEN_STEAM):
            uri = option.target if kind == OptionKind.OPEN_WEBSITE else f"steam://store/{option.target}"
            Gtk.UriLauncher.new(uri).launch(self, None, None)
            self.record(option, report, "launched")
        elif kind == OptionKind.CONVERT_PACKAGE:
            self.hand_over(option, report, lambda: runner.open_converter(option, report),
                           _("Opened in big-pkg-installer."))
        elif kind in RUN_KINDS:
            RunDialog(self, option, report).present(self)
        elif option.confirm:
            dialog = Adw.AlertDialog(heading=_("Install “{name}”?").format(name=option.title), body=option.confirm)
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("install", action_text(kind))
            dialog.set_response_appearance("install", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")
            dialog.connect("response", lambda _dialog, response: ProgressPage(self, option, report).start()
                           if response == "install" else None)
            dialog.present(self)
        else:
            ProgressPage(self, option, report).start()

    def hand_over(self, option: Option, report: FileReport | None, start: Callable[[], Any], started: str) -> None:
        """Call start(), which hashes the whole file again before it hands it to another program."""
        if self._handing_over:  # a second click while a large file is read
            return
        self._handing_over = True

        def done(result) -> None:
            self._handing_over = False
            launched = result is not None and result.outcome == "launched"
            self.record(option, report, str(result.outcome) if result else "failed")
            self.toast(started if launched else (result and result.message) or _("Could not run the file."))
        _in_background(start, done, "hand-over")

    def record(self, option: Option, report: FileReport | None, result: str) -> None:
        history.record(report.name if report else option.title,
                       report.identity.sha256 if report and report.identity else "",
                       report.format if report else "", option.app_id, str(option.kind), result)

    # -- other pages --------------------------------------------------------------
    def _push_only(self, page: Adw.NavigationPage) -> None:
        """Push a page of which the window holds one: an older one in the stack goes away."""
        tag = page.get_tag()
        if self.nav.find_page(tag):
            self.nav.replace([p for p in self._pages() if p.get_tag() != tag] + [page])
        else:
            self.nav.push(page)

    def show_search(self) -> None:
        self._push_only(SearchPage(self).build())

    def show_history(self) -> None:
        self._push_only(HistoryPage(self).build())

    def show_preferences(self) -> None:
        from .preferences import PreferencesDialog
        PreferencesDialog(self).present(self)


# ---------------------------------------------------------------------------------
class ResultPage:
    def __init__(self, win: Window, analysis: Analysis) -> None:
        self.win = win
        self.analysis = analysis

    def build(self) -> Adw.NavigationPage:
        """The page owns the widgets. Handlers hold `self`, so a widget kept here would never be freed."""
        win, analysis = self.win, self.analysis
        report = analysis.report
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=24, margin_bottom=24, margin_start=16, margin_end=16)
        self.box = box
        if report.error:
            box.append(Adw.StatusPage(icon_name="dialog-error-symbolic", title=_("Could not analyze"),
                                      description=error_text(report.error)))
            del self.box
            return win._page(_("Result"), box)
        catalog = win.app.resolver().catalog
        entry = catalog.get(analysis.entry_id) if analysis.entry_id else None
        self._hero(report, entry)
        self._findings(report, Severity.DANGER, _("Be careful with this file"), "danger")
        self._findings(report, Severity.WARNING, _("Worth a look"), "warning")
        if analysis.message:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.add_css_class("alert-card")
            card.add_css_class("info")
            card.append(_icon("dialog-information-symbolic", 24))
            card.append(_label(analysis.message))
            box.append(card)
        if analysis.level == Level.AMBIGUOUS:
            self._ambiguous()
        self._recommended()
        self._options()
        self._original()
        _add_not_consulted(box, analysis.providers_offline)
        self._details(report)
        self._footer()
        del self.box
        return win._page(entry["name"] if entry else _("Result"), box)

    # hero ---------------------------------------------------------------------
    def _hero(self, report, entry) -> None:
        a = self.analysis
        icon_name = ""
        if entry:
            from ..resolvers.resolver import _icon_for
            icon_name = _icon_for(entry)
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        hero.append(_icon(icon_name, 96, FORMAT_ICON.get(report.format, "application-x-executable")))
        file_label = _label(visible(report.name), "dim-label", "file-name", xalign=0.5)
        file_label.set_tooltip_text(visible(report.path))
        hero.append(file_label)
        if entry:
            what = f"{format_text(report)}: {entry['name']}"
            if not a.recommended:
                headline = entry["name"]
            elif report.platform == Platform.WINDOWS:
                headline = _("We found a better way to use this program on Linux.")
            else:
                headline = _("We found the best way to install this program.")
            hero.append(_label(headline, "hero-title", xalign=0.5))
            hero.append(_label(what, xalign=0.5))
        else:
            title = _("Choose which program this is") if a.level == Level.AMBIGUOUS \
                else _("We could not identify this program")
            hero.append(_label(title, "hero-title", xalign=0.5))
            hero.append(_label(format_text(report), xalign=0.5))
        badges = Adw.WrapBox(child_spacing=6, line_spacing=6, halign=Gtk.Align.CENTER, justify=Adw.JustifyMode.NONE)
        css = {"confirmed": "same", "probable": "alt", "ambiguous": "compat", "unknown": "neutral"}[a.level]
        badges.append(_badge(level_text(a.level), css))
        platform = {Platform.WINDOWS: _("Made for Windows"), Platform.LINUX: _("Made for Linux"),
                    Platform.JAVA: _("Java")}.get(report.platform)
        if platform:
            badges.append(_badge(platform, "neutral"))
        if report.architecture not in ("", "any"):
            badges.append(_badge(report.architecture, "neutral"))
        hero.append(badges)
        if entry:
            hero.append(_label(_("Identified by name and file details; it is not a guarantee of origin."),
                               "dim-label", "caption", xalign=0.5))
        self.box.append(hero)

    def _findings(self, report: FileReport, severity: Severity, title: str, css: str) -> None:
        findings = [f for f in report.findings if f.severity == severity]
        if not findings:
            return
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("alert-card")
        card.add_css_class(css)
        card.append(_label(title, "heading"))
        for f in findings:
            card.append(_label("• " + finding_text(f)))
        self.box.append(card)

    def _ambiguous(self) -> None:
        group = Adw.PreferencesGroup(title=_("Which of these is it?"),
                                     description=_("The file matches more than one program. Choose one; "
                                                   "nothing is installed yet."))
        for cand in self.analysis.candidates[:4]:
            row = Adw.ActionRow(title=GLib.markup_escape_text(cand.name), activatable=True)
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _r, c=cand: self.win.analyze(self.analysis.report.path, c.entry_id))
            group.add(row)
        self.box.append(group)

    # recommended ------------------------------------------------------------------
    def _recommended(self) -> None:
        opt = self.analysis.recommended
        if not opt:
            return
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("recommend-card")
        card.append(_label(_("RECOMMENDED FOR BIGLINUX"), "eyebrow"))
        row = Gtk.Box(spacing=14)
        row.append(_icon(opt.icon, 48))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        text.append(_label(opt.title, "option-title"))
        badges = Adw.WrapBox(child_spacing=6, line_spacing=4)
        badges.append(_badge(relation_text(opt.relation), RELATION_CLASS[opt.relation]))
        badges.append(_badge(opt.source_label, "neutral"))
        text.append(badges)
        row.append(text)
        card.append(row)
        card.append(_label(self._why(opt), "dim-label"))
        if opt.note:
            card.append(_label(opt.note, "caption"))
        if not opt.available:
            card.append(_label(opt.unavailable_reason, "caption"))
            self.box.append(card)
            return
        button = Gtk.Button(label=self._primary_label(opt), halign=Gtk.Align.END)
        button.add_css_class("suggested-action")
        button.add_css_class("pill")
        button.connect("clicked", lambda *_: self.win.activate_option(opt, self.analysis.report))
        card.append(button)
        self.box.append(card)
        GLib.idle_add(lambda: button.grab_focus() and False)

    @staticmethod
    def _primary_label(opt: Option) -> str:
        if opt.kind == OptionKind.OPEN_INSTALLED:
            return _("Open installed program")
        if opt.kind in (OptionKind.INSTALL_REPO, OptionKind.INSTALL_FLATPAK, OptionKind.INSTALL_AUR):
            return _("Install Linux version") if opt.relation == Relation.SAME else _("Install {name}").format(name=opt.title)
        return action_text(opt.kind)

    @staticmethod
    def _why(opt: Option) -> str:
        return {
            OptionKind.OPEN_INSTALLED: _("It is already installed: nothing to download."),
            OptionKind.INSTALL_REPO: _("Comes from the system repositories: tested with BigLinux and "
                                       "updated with the rest of the system."),
            OptionKind.INSTALL_FLATPAK: _("Flatpak from {source}: installed apart from the system "
                                          "packages, with its own updates.").format(source=opt.source_label),
            OptionKind.INSTALL_AUR: _("Built from the AUR, the community repository."),
            OptionKind.OPEN_WEBSITE: _("The developer offers a Linux version on the official website."),
            OptionKind.OPEN_STEAM: _("Available on Steam, which runs it on Linux."),
            OptionKind.INSTALL_FLATPAKREF: _("This file points to a Flatpak app."),
            OptionKind.INSTALL_PACKAGE_FILE: _("An Arch package can be installed directly."),
        }.get(opt.kind, "")

    # other options -----------------------------------------------------------------
    def _options(self) -> None:
        rest = [o for o in self.analysis.options
                if o is not self.analysis.recommended and o.kind not in RUN_KINDS
                and o.relation != Relation.COMPATIBILITY]
        if not rest:
            return
        group = Adw.PreferencesGroup(title=_("Other options") if self.analysis.recommended else _("Options"))
        for opt in rest:
            group.add(_option_row(self.win, opt, self.analysis.report))
        self.box.append(group)


    def _original(self) -> None:
        runs = [o for o in self.analysis.options if o.kind in RUN_KINDS or o.relation == Relation.COMPATIBILITY]
        report = self.analysis.report
        if not runs and not report.preview:
            return
        group = Adw.PreferencesGroup(title=_("Original file"),
                                     description=_("Run it only if you trust where it came from."))
        if report.preview:
            row = Adw.ActionRow(title=_("View the content"), activatable=True,
                                subtitle=_("Read the script before deciding."))
            row.add_prefix(_icon("text-x-script-symbolic", 24))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda *_: self.win.nav.push(_script_page(self.win, report)))
            group.add(row)
        for opt in runs:
            group.add(_option_row(self.win, opt, report))
        self.box.append(group)

    # details ---------------------------------------------------------------------------
    def _details(self, report) -> None:
        group = Adw.PreferencesGroup(title=_("Details"))
        expander = Adw.ExpanderRow(title=_("Technical details"),
                                   subtitle=_("Type, hash, origin and file information"))
        def add(title, value, copy=False):
            if not value:
                return
            row = Adw.ActionRow(title=GLib.markup_escape_text(visible(title)),
                                subtitle=GLib.markup_escape_text(visible(str(value))),
                                subtitle_selectable=True)
            row.add_css_class("property")
            if copy:
                b = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER,
                               tooltip_text=_("Copy"))
                b.add_css_class("flat")
                b.connect("clicked", self._copy, str(value))
                row.add_suffix(b)
            expander.add_row(row)
        add(_("Type"), format_text(report))
        add(_("Size"), GLib.format_size(report.size))
        if report.identity:
            add("SHA-256", report.identity.sha256, copy=True)
        if report.origin_url:
            add(_("Downloaded from"), report.origin_url, copy=True)
        add(_("Location"), report.path)
        add(_("Symbolic link to"), report.symlink_target)
        add(_("Executable permission"), _("Yes") if report.executable_bit else _("No"))
        for key, value in sorted(report.metadata.items()):
            add(key, value)
        for f in report.findings:
            if f.severity == Severity.INFO:
                add(_("Note"), finding_text(f))
        for c in self.analysis.candidates[:3]:
            add(_("Candidate"), f"{c.name} · {c.score} · {', '.join(map(reason_text, c.reasons))}")
        for opt in self.analysis.options:
            if opt.command:
                add(_("Command for “{title}”").format(title=opt.title), " ".join(opt.command))
        group.add(expander)
        self.box.append(group)

    def _copy(self, _button, text: str) -> None:
        self.win.get_clipboard().set(text)
        self.win.toast(_("Copied"))

    def _footer(self) -> None:
        box = Adw.WrapBox(child_spacing=8, line_spacing=8, halign=Gtk.Align.CENTER)
        other = Gtk.Button(label=_("Analyze another file"), action_name="app.open")
        other.add_css_class("pill")
        report = Gtk.Button(label=_("Report a wrong match"))
        report.add_css_class("pill")
        report.add_css_class("flat")
        report.connect("clicked", self._report_wrong)
        box.append(other)
        box.append(report)
        self.box.append(box)

    def _report_wrong(self, *_args) -> None:
        a = self.analysis
        r = a.report
        meta = {k: v for k, v in r.metadata.items() if not k.endswith(("Copyright",))}
        text = "\n".join([
            "### Big Trust Alt — wrong or missing match",
            f"- file name: `{visible(r.name)}`",
            f"- format: {r.format} · {r.architecture}",
            f"- sha256: {r.identity.sha256 if r.identity else '?'}",
            f"- origin host: {host_of(r.origin_url) or '-'}",
            f"- result: {a.level} {a.entry_id or ''}",
            f"- candidates: {', '.join(f'{c.entry_id}={c.score}' for c in a.candidates) or '-'}",
            "- metadata:",
            *[visible(f"  - {k}: {v}") for k, v in sorted(meta.items())],
            "",
            "Expected program: ",
        ])
        dialog = Adw.AlertDialog(
            heading=_("Report a wrong match"),
            body=_("This report was copied to the clipboard. It has no folder names or personal "
                   "data; check it before posting. Nothing is sent automatically."),
        )
        view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(text)
        view.add_css_class("script-view")
        scroller = Gtk.ScrolledWindow(child=view, min_content_height=160, max_content_height=260,
                                      propagate_natural_height=True)
        dialog.set_extra_child(scroller)
        dialog.add_response("close", _("Close"))
        dialog.add_response("issue", _("Open the issue page"))
        dialog.set_default_response("close")
        self.win.get_clipboard().set(text)

        def on_response(_d, response):
            if response == "issue":
                Gtk.UriLauncher.new("https://github.com/big-windowmaker/big-trust-alt/issues/new").launch(
                    self.win, None, None)
        dialog.connect("response", on_response)
        dialog.present(self.win)


# ---------------------------------------------------------------------------------------
class RunDialog(Adw.AlertDialog):
    """Explicit confirmation before running the original file."""

    def __init__(self, win: Window, option: Option, report: FileReport | None) -> None:
        windows = option.kind in (OptionKind.RUN_WINE, OptionKind.RUN_BOTTLES)
        body = [_("Programs run with your permissions: they can read and change your files.")]
        if windows:
            body.append(_("Wine is not a sandbox. Prefer the Linux options when there is one."))
        notes = [f for f in report.findings
                 if f.severity != Severity.INFO or f.code == "signature-unverified"] if report else []
        if notes:
            body.append(_("Notes about this file:") + "\n" + "\n".join("• " + finding_text(f) for f in notes))
        super().__init__(heading=_("Run “{name}”?").format(name=visible(report.name if report else option.title)),
                         body="\n\n".join(b for b in body if b.strip()))
        self.win, self.option, self.report = win, option, report
        extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.make_exec = None
        if option.command[0] == option.target and report and not report.executable_bit:
            self.make_exec = _check(_("Allow this file to run (mark as executable)"))
            extra.append(self.make_exec)
        self.terminal = _check(_("Open in a terminal to see its messages"))
        self.terminal.set_active(bool(report and report.format in ("script", "makeself")))
        if option.kind != OptionKind.RUN_BOTTLES:
            extra.append(self.terminal)
        if report and report.identity:
            extra.append(_label("SHA-256: " + report.identity.sha256, "caption", "dim-label", selectable=True))
        self.set_extra_child(extra)
        self.add_response("cancel", _("Cancel"))
        self.add_response("run", _("Run"))
        self.set_response_appearance("run", Adw.ResponseAppearance.DESTRUCTIVE)
        self.set_default_response("cancel")
        self.set_close_response("cancel")
        if self.make_exec:
            self.set_response_enabled("run", False)
            self.make_exec.connect("toggled", lambda b: self.set_response_enabled("run", b.get_active()))
        self.connect("response", self._on_response)

    def _on_response(self, _d, response) -> None:
        if response != "run":
            return
        from ..installers.runner import run_original
        make_executable = bool(self.make_exec and self.make_exec.get_active())
        in_terminal = self.terminal.get_active()
        self.win.hand_over(self.option, self.report,
                           lambda: run_original(self.option, self.report, make_executable, in_terminal),
                           _("Started."))


# ---------------------------------------------------------------------------------------
class ProgressPage:
    def __init__(self, win: Window, option: Option, report: FileReport | None) -> None:
        from ..installers.runner import Job
        self.win, self.option, self.report = win, option, report
        self.job = Job(option, report, on_line=lambda line: GLib.idle_add(self._line, line))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                      margin_top=32, margin_bottom=24, margin_start=16, margin_end=16)
        self.icon = _icon(option.icon, 80, KIND_ICON[option.kind])
        box.append(self.icon)
        self.title = _label(_("Installing {name}").format(name=option.title), "title-2", xalign=0.5)
        box.append(self.title)
        self.status = _label(_("Starting…"), "dim-label", xalign=0.5)
        box.append(self.status)
        self.bar = Gtk.ProgressBar(show_text=False)
        box.append(self.bar)
        self.log = Gtk.TextView(editable=False, monospace=True, cursor_visible=False,
                                wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        self.log.add_css_class("script-view")
        # Not a Gtk.Expander: collapsed, it keeps the keyboard focus and Tab never leaves it.
        messages = Adw.ExpanderRow(title=_("Show messages"))
        messages.add_row(Gtk.ScrolledWindow(child=self.log, min_content_height=160))
        group = Adw.PreferencesGroup()
        group.add(messages)
        box.append(group)
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.cancel = Gtk.Button(label=_("Cancel"), sensitive=self.job.cancellable)
        self.cancel.add_css_class("pill")
        self.cancel.connect("clicked", self._cancel)
        if not self.job.cancellable:
            self.cancel.set_tooltip_text(_("Cancel in the Pamac window."))
        self.open = Gtk.Button(label=_("Open"), visible=False)
        self.open.add_css_class("pill")
        self.open.add_css_class("suggested-action")
        self.open.connect("clicked", self._open)
        buttons.append(self.cancel)
        buttons.append(self.open)
        box.append(buttons)
        self.page = win._page(_("Installation"), box)
        self.page.set_can_pop(False)
        self._pulse = 0

    def start(self) -> None:
        self.win.nav.push(self.page)
        self._pulse = GLib.timeout_add(120, self._tick)
        _in_background(self.job.run, self._done, "install")

    def _cancel(self, _button) -> None:
        self.job.cancel()
        self.status.set_text(_("Cancelling…"))

    def _tick(self) -> bool:
        self.bar.pulse()
        return True

    def _line(self, line: str) -> bool:
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), line + "\n")
        self.status.set_text(line[:120])
        import re
        m = re.search(r"(\d{1,3})%", line)
        if m and self._pulse:
            GLib.source_remove(self._pulse)
            self._pulse = 0
        if m:
            self.bar.set_fraction(min(int(m.group(1)), 100) / 100)
        return False

    def _done(self, result) -> None:
        from ..installers.runner import Outcome, Result
        result = result or Result(Outcome.FAILED, error_text("unexpected"))
        if self._pulse:
            GLib.source_remove(self._pulse)
            self._pulse = 0
        self.cancel.set_visible(False)
        self.page.set_can_pop(True)
        self.win.record(self.option, self.report, str(result.outcome))
        if result.outcome == Outcome.DONE:
            self.bar.set_fraction(1)
            self.title.set_text(_("{name} is installed").format(name=self.option.title))
            self.status.set_text(result.message or _("Installed and verified."))
            self.open.set_visible(self.option.kind in (OptionKind.INSTALL_REPO, OptionKind.INSTALL_FLATPAK,
                                                       OptionKind.INSTALL_AUR))
            self.open.grab_focus()
            # The page before this one still offers to install the program.
            offer = self.win.nav.get_previous_page(self.page)
            if offer and offer.get_tag() != "home":
                self.win.nav.replace([p for p in self.win._pages() if p is not offer])
            _in_background(self._resolve_again, self._show_again, "refresh")
        else:
            self.bar.set_fraction(0)
            self.title.set_text({Outcome.CANCELLED: _("Installation cancelled")}.get(
                result.outcome, _("Installation not completed")))
            self.status.set_text(result.message)

    def _resolve_again(self) -> Analysis | None:
        resolver = self.win.app.resolver()
        resolver.system.repos.refresh_installed()
        resolver.system.flatpak.refresh()
        return resolver.analyze(self.report) if self.report else None

    def _show_again(self, analysis: Analysis | None) -> None:
        """Put the result back under this page: after installing Wine, the file itself can run."""
        pages = self.win._pages()
        if analysis and self.page in pages:
            pages.insert(pages.index(self.page), ResultPage(self.win, analysis).build())
            self.win.nav.replace(pages)

    def _open(self, *_args) -> None:
        opt = self.option
        if opt.kind == OptionKind.INSTALL_FLATPAK:
            from ..installers.runner import launch_detached
            launch_detached(["flatpak", "run", opt.target])
            return
        entry = self.win.app.resolver().catalog.get(opt.app_id) or {}
        for desktop_id in entry.get("linux", {}).get("desktop", ()):
            if _launch_desktop(self.win, desktop_id):
                return
        self.win.toast(_("Installed; find it in the applications menu."))


# ---------------------------------------------------------------------------------------
def _script_page(win: Window, report: FileReport) -> Adw.NavigationPage:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                  margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
    hints = [f for f in report.findings if f.code.startswith("script-")]
    if hints:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("alert-card")
        card.add_css_class("info")
        card.append(_label(_("Worth a look (hints, not a verdict):"), "heading"))
        for f in hints:
            card.append(_label("• " + finding_text(f)))
        box.append(card)
    box.append(_label(_("First lines of the file, shown as text. Nothing was run."), "dim-label", "caption"))
    view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, vexpand=True,
                        wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.add_css_class("script-view")
    view.add_css_class("card")
    view.get_buffer().set_text(report.preview)
    box.append(view)
    return win._page(_("Content"), box)


class SearchPage:
    def __init__(self, win: Window) -> None:
        self.win = win

    def build(self) -> Adw.NavigationPage:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        self.entry = Gtk.SearchEntry(placeholder_text=_("A Windows program, e.g. Photoshop"))
        self.entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Find an alternative")])
        self.entry.connect("search-changed", self._changed)
        box.append(self.entry)
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results.add_css_class("boxed-list")
        box.append(self.results)
        self._changed(self.entry)
        GLib.idle_add(lambda: self.entry.grab_focus() and False)
        return self.win._page(_("Find an alternative"), box, tag="search")

    def _changed(self, entry) -> None:
        text = entry.get_text().strip()
        hint = _("Nothing found for “{text}”.").format(text=text)
        if len(text) < 2:
            hint = _("Type a program name to see its Linux options.")
        self.results.set_placeholder(None)  # remove_all() takes the placeholder too
        self.results.remove_all()
        self.results.set_placeholder(_label(hint, "dim-label", xalign=0.5))
        if len(text) < 2:
            return
        for item in self.win.app.resolver().search(text)[:12]:
            from ..resolvers.resolver import _icon_for
            row = Adw.ActionRow(title=GLib.markup_escape_text(item["name"]),
                                subtitle=GLib.markup_escape_text(item.get("vendor", "")), activatable=True)
            row.add_prefix(_icon(_icon_for(item), 32))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _row, win=self.win, entry=item: _open_entry(win, entry))
            self.results.append(row)


def _open_entry(win: Window, entry: dict) -> None:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                  margin_top=24, margin_bottom=24, margin_start=16, margin_end=16)
    from ..resolvers.resolver import _icon_for
    box.append(_icon(_icon_for(entry), 80))
    box.append(_label(entry["name"], "hero-title", xalign=0.5))
    if entry.get("message"):
        box.append(_label(pick(entry["message"]), xalign=0.5))
    spinner = Adw.Spinner(height_request=32)
    box.append(spinner)
    win.nav.push(win._page(entry["name"], box))

    def fill(result: tuple[list[Option], list[str]] | None) -> None:
        box.remove(spinner)
        if result is None:
            box.append(_label(error_text("unexpected"), "dim-label", xalign=0.5))
            return
        options, unanswered = result
        _add_not_consulted(box, unanswered)
        if not options:
            if not unanswered:
                box.append(_label(_("No Linux option is known for this program yet."), "dim-label", xalign=0.5))
            return
        same = [o for o in options if o.relation == Relation.SAME]
        other = [o for o in options if o.relation != Relation.SAME]
        for title, items in ((_("Same program"), same), (_("Alternatives"), other)):
            if items:
                group = Adw.PreferencesGroup(title=title)
                for opt in items:
                    group.add(_option_row(win, opt, None))
                box.append(group)
        if other and not same:
            box.append(_label(_("These are different programs with a similar purpose, not "
                                "Linux versions of {name}.").format(name=entry["name"]),
                              "dim-label", "caption"))

    _in_background(lambda: win.app.resolver().entry_analysis(entry["id"]), fill, "options")


class HistoryPage:
    def __init__(self, win: Window) -> None:
        self.win = win

    def build(self) -> Adw.NavigationPage:
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                           margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        clear = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=_("Clear history"))
        clear.connect("clicked", self._clear)
        self._fill()
        return self.win._page(_("History"), self.box, tag="history", header_end=[clear])

    def _fill(self) -> None:
        while (child := self.box.get_first_child()) is not None:
            self.box.remove(child)
        items = history.entries()
        if not items:
            self.box.append(Adw.StatusPage(icon_name="document-open-recent-symbolic",
                                           title=_("No history"),
                                           description=_("Analyzed files and your choices appear here. "
                                                         "Only file names are kept, never folders.")))
            return
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        listbox.add_css_class("boxed-list")
        catalog = self.win.app.resolver().catalog
        for item in items[:200]:
            when = GLib.DateTime.new_from_unix_local(int(item.get("time", 0))).format("%x %H:%M")
            app = catalog.get(item.get("app", "")) if item.get("app") else None
            event = history_text(str(item.get("action", "")), str(item.get("result", "")))
            sub = " · ".join(x for x in (when, app["name"] if app else "", event) if x)
            row = Adw.ActionRow(title=GLib.markup_escape_text(visible(str(item.get("file", "?")))),
                                subtitle=GLib.markup_escape_text(sub))
            listbox.append(row)
        self.box.append(listbox)

    def _clear(self, *_args) -> None:
        history.clear()
        self._fill()
        self.win.toast(_("History cleared"))
