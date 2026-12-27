"""The page that says what a file is and what can be done with it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from gi.repository import Adw, GLib, Gtk

from ..core.messages import action_text, error_text, finding_text, format_text, level_text, reason_text, relation_text
from ..core.model import Analysis, FileReport, Level, Option, OptionKind, Platform, Relation, Severity
from ..i18n import _
from ..security.fileinfo import host_of, visible
from .widgets import RUN_KINDS, add_not_consulted, badge, focus_shown, icon, label, option_row

if TYPE_CHECKING:
    from .window import Window

RELATION_CLASS = {
    Relation.SAME: "same",
    Relation.SUCCESSOR: "alt",
    Relation.ALTERNATIVE: "alt",
    Relation.WEB: "alt",
    Relation.LAUNCHER: "alt",
    Relation.COMPATIBILITY: "compat",
    Relation.ORIGINAL: "original",
}
FORMAT_ICON = {
    "exe": "application-x-ms-dos-executable",
    "msi": "application-x-msi",
    "deb": "application-vnd.debian.binary-package",
    "rpm": "application-x-rpm",
    "appimage": "application-x-executable",
    "jar": "application-x-java-archive",
    "script": "text-x-script",
    "arch-package": "package-x-generic",
}


class ResultPage:
    def __init__(self, win: Window, analysis: Analysis) -> None:
        self.win = win
        self.analysis = analysis

    def build(self) -> Adw.NavigationPage:
        """The page owns the widgets. Handlers hold `self`, so a widget kept here would never be freed."""
        win, analysis = self.win, self.analysis
        report = analysis.report
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=24, margin_bottom=24, margin_start=16, margin_end=16
        )
        self.box = box
        if report.error:
            box.append(
                Adw.StatusPage(
                    icon_name="dialog-error-symbolic", title=_("Could not analyze"), description=error_text(report.error)
                )
            )
            del self.box
            return win.make_page(_("Result"), box)
        catalog = win.app.resolver().catalog
        entry = catalog.get(analysis.entry_id) if analysis.entry_id else None
        self._hero(report, entry)
        self._findings(report, Severity.DANGER, _("Be careful with this file"), "danger")
        self._findings(report, Severity.WARNING, _("Worth a look"), "warning")
        if analysis.message:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.add_css_class("alert-card")
            card.add_css_class("info")
            card.append(icon("dialog-information-symbolic", 24))
            card.append(label(analysis.message))
            box.append(card)
        if analysis.level == Level.AMBIGUOUS:
            self._ambiguous()
        self._recommended()
        self._options()
        self._original()
        add_not_consulted(box, analysis.providers_offline)
        self._details(report)
        self._footer()
        del self.box
        return win.make_page(entry["name"] if entry else _("Result"), box)

    # hero
    def _hero(self, report, entry) -> None:
        a = self.analysis
        icon_name = ""
        if entry:
            from ..resolvers.resolver import _icon_for

            icon_name = _icon_for(entry)
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        hero.append(icon(icon_name, 96, FORMAT_ICON.get(report.format, "application-x-executable")))
        file_label = label(visible(report.name), "dim-label", "file-name", xalign=0.5)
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
            hero.append(label(headline, "hero-title", xalign=0.5))
            hero.append(label(what, xalign=0.5))
        else:
            title = _("Choose which program this is") if a.level == Level.AMBIGUOUS else _("We could not identify this program")
            hero.append(label(title, "hero-title", xalign=0.5))
            hero.append(label(format_text(report), xalign=0.5))
        badges = Adw.WrapBox(child_spacing=6, line_spacing=6, halign=Gtk.Align.CENTER, justify=Adw.JustifyMode.NONE)
        css = {"confirmed": "same", "probable": "alt", "ambiguous": "compat", "unknown": "neutral"}[a.level]
        badges.append(badge(level_text(a.level), css))
        platform = {Platform.WINDOWS: _("Made for Windows"), Platform.LINUX: _("Made for Linux"), Platform.JAVA: _("Java")}.get(
            report.platform
        )
        if platform:
            badges.append(badge(platform, "neutral"))
        if report.architecture not in ("", "any"):
            badges.append(badge(report.architecture, "neutral"))
        hero.append(badges)
        if entry:
            hero.append(
                label(
                    _("Identified by name and file details; it is not a guarantee of origin."), "dim-label", "caption", xalign=0.5
                )
            )
        self.box.append(hero)

    def _findings(self, report: FileReport, severity: Severity, title: str, css: str) -> None:
        findings = [f for f in report.findings if f.severity == severity]
        if not findings:
            return
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("alert-card")
        card.add_css_class(css)
        card.append(label(title, "heading"))
        for f in findings:
            card.append(label("• " + finding_text(f)))
        self.box.append(card)

    def _ambiguous(self) -> None:
        group = Adw.PreferencesGroup(
            title=_("Which of these is it?"),
            description=_("The file matches more than one program. Choose one; nothing is installed yet."),
        )
        for cand in self.analysis.candidates[:4]:
            row = Adw.ActionRow(title=GLib.markup_escape_text(cand.name), activatable=True)
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda _r, c=cand: self.win.analyze(self.analysis.report.path, c.entry_id))
            group.add(row)
        self.box.append(group)

    # recommended
    def _recommended(self) -> None:
        opt = self.analysis.recommended
        if not opt:
            return
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("recommend-card")
        card.append(label(_("RECOMMENDED FOR BIGLINUX"), "eyebrow"))
        row = Gtk.Box(spacing=14)
        row.append(icon(opt.icon, 48))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        text.append(label(opt.title, "option-title"))
        badges = Adw.WrapBox(child_spacing=6, line_spacing=4)
        badges.append(badge(relation_text(opt.relation), RELATION_CLASS[opt.relation]))
        badges.append(badge(opt.source_label, "neutral"))
        text.append(badges)
        row.append(text)
        card.append(row)
        card.append(label(self._why(opt), "dim-label"))
        if opt.note:
            card.append(label(opt.note, "caption"))
        if not opt.available:
            card.append(label(opt.unavailable_reason, "caption"))
            self.box.append(card)
            return
        button = Gtk.Button(label=self._primary_label(opt), halign=Gtk.Align.END)
        button.add_css_class("suggested-action")
        button.add_css_class("pill")
        button.connect("clicked", lambda *_: self.win.activate_option(opt, self.analysis))
        card.append(button)
        self.box.append(card)
        GLib.idle_add(focus_shown, button)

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
            OptionKind.INSTALL_REPO: _(
                "Comes from the system repositories: tested with BigLinux and updated with the rest of the system."
            ),
            OptionKind.INSTALL_FLATPAK: _(
                "Flatpak from {source}: installed apart from the system packages, with its own updates."
            ).format(source=opt.source_label),
            OptionKind.INSTALL_AUR: _("Built from the AUR, the community repository."),
            OptionKind.OPEN_WEBSITE: _("The developer offers a Linux version on the official website."),
            OptionKind.OPEN_STEAM: _("Available on Steam, which runs it on Linux."),
            OptionKind.INSTALL_FLATPAKREF: _("This file points to a Flatpak app."),
            OptionKind.INSTALL_PACKAGE_FILE: _("An Arch package can be installed directly."),
        }.get(opt.kind, "")

    # other options
    def _options(self) -> None:
        rest = [
            o
            for o in self.analysis.options
            if o is not self.analysis.recommended and o.kind not in RUN_KINDS and o.relation != Relation.COMPATIBILITY
        ]
        if not rest:
            return
        group = Adw.PreferencesGroup(title=_("Other options") if self.analysis.recommended else _("Options"))
        for opt in rest:
            group.add(option_row(self.win, opt, self.analysis))
        self.box.append(group)

    def _original(self) -> None:
        runs = [o for o in self.analysis.options if o.kind in RUN_KINDS or o.relation == Relation.COMPATIBILITY]
        report = self.analysis.report
        if not runs and not report.preview:
            return
        group = Adw.PreferencesGroup(title=_("Original file"), description=_("Run it only if you trust where it came from."))
        if report.preview:
            row = Adw.ActionRow(title=_("View the content"), activatable=True, subtitle=_("Read the script before deciding."))
            row.add_prefix(icon("text-x-script-symbolic", 24))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            row.connect("activated", lambda *_: self.win.nav.push(_script_page(self.win, report)))
            group.add(row)
        for opt in runs:
            group.add(option_row(self.win, opt, self.analysis))
        self.box.append(group)

    # details
    def _details(self, report) -> None:
        group = Adw.PreferencesGroup(title=_("Details"))
        expander = Adw.ExpanderRow(title=_("Technical details"), subtitle=_("Type, hash, origin and file information"))

        def add(title, value, copy=False):
            if not value:
                return
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(visible(title)),
                subtitle=GLib.markup_escape_text(visible(str(value))),
                subtitle_selectable=True,
            )
            row.add_css_class("property")
            if copy:
                b = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, tooltip_text=_("Copy"))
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

    def _copy(self, button: Gtk.Button, text: str) -> None:
        self.win.get_clipboard().set(text)
        button.set_icon_name("object-select-symbolic")
        button.set_tooltip_text(_("Copied"))
        self.win.announce(_("Copied"), Gtk.AccessibleAnnouncementPriority.MEDIUM)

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
        text = "\n".join(
            [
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
            ]
        )
        dialog = Adw.AlertDialog(
            heading=_("Report a wrong match"),
            body=_(
                "This report was copied to the clipboard. It has no folder names or personal "
                "data; check it before posting. Nothing is sent automatically."
            ),
        )
        view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(text)
        view.add_css_class("script-view")
        scroller = Gtk.ScrolledWindow(child=view, min_content_height=160, max_content_height=260, propagate_natural_height=True)
        dialog.set_extra_child(scroller)
        dialog.add_response("close", _("Close"))
        dialog.add_response("issue", _("Open the issue page"))
        dialog.set_default_response("close")
        self.win.get_clipboard().set(text)

        def on_response(_d, response):
            if response == "issue":
                Gtk.UriLauncher.new("https://github.com/big-windowmaker/big-trust-alt/issues/new").launch(self.win, None, None)

        dialog.connect("response", on_response)
        dialog.present(self.win)


def _script_page(win: Window, report: FileReport) -> Adw.NavigationPage:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
    hints = [f for f in report.findings if f.code.startswith("script-")]
    if hints:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("alert-card")
        card.add_css_class("info")
        card.append(label(_("Worth a look (hints, not a verdict):"), "heading"))
        for f in hints:
            card.append(label("• " + finding_text(f)))
        box.append(card)
    box.append(label(_("First lines of the file, shown as text. Nothing was run."), "dim-label", "caption"))
    view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, vexpand=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.add_css_class("script-view")
    view.add_css_class("card")
    view.get_buffer().set_text(report.preview)
    box.append(view)
    return win.make_page(_("Content"), box)
