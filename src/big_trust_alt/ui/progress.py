"""The page of a running installation."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from gi.repository import Adw, GLib, Gtk

from ..core.messages import error_text
from ..core.model import Analysis, Option, OptionKind
from ..i18n import _
from .result import ResultPage
from .widgets import KIND_ICON, focus_shown, icon, in_background, label, launch_desktop

if TYPE_CHECKING:
    from .window import Window


class ProgressPage:
    def __init__(self, win: Window, option: Option, analysis: Analysis | None) -> None:
        from ..installers.runner import Job

        self.win, self.option, self.analysis = win, option, analysis
        self.report = analysis.report if analysis else None
        self.job = Job(option, self.report, on_line=lambda line: GLib.idle_add(self._line, line))
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=32, margin_bottom=24, margin_start=16, margin_end=16
        )
        self.icon = icon(option.icon, 80, KIND_ICON[option.kind])
        box.append(self.icon)
        self.title = label(_("Installing {name}").format(name=option.title), "title-2", xalign=0.5)
        box.append(self.title)
        self.status = label(_("Starting…"), "dim-label", xalign=0.5)
        box.append(self.status)
        self.bar = Gtk.ProgressBar(show_text=False)
        box.append(self.bar)
        self.log = Gtk.TextView(
            editable=False, monospace=True, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False
        )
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
        self.page = win.make_page(_("Installation"), box)
        self.page.set_can_pop(False)
        self._pulse = 0

    def start(self) -> None:
        self.win.nav.push(self.page)
        self._pulse = GLib.timeout_add(120, self._tick)
        in_background(self.job.run, self._done, "install")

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
            self.open.set_visible(self.option.kind in (OptionKind.INSTALL_REPO, OptionKind.INSTALL_FLATPAK, OptionKind.INSTALL_AUR))
            focus_shown(self.open)
            # The page before this one still offers to install the program.
            offer = self.win.nav.get_previous_page(self.page)
            if offer and offer.get_tag() != "home":
                self.win.nav.replace([p for p in self.win.pages() if p is not offer])
            in_background(self._resolve_again, self._show_again, "refresh")
        else:
            self.bar.set_fraction(0)
            self.title.set_text(
                {Outcome.CANCELLED: _("Installation cancelled")}.get(result.outcome, _("Installation not completed"))
            )
            self.status.set_text(result.message)

    def _resolve_again(self) -> Analysis | None:
        resolver = self.win.app.resolver()
        resolver.system.repos.refresh_installed()
        resolver.system.flatpak.refresh()
        if not self.analysis:
            return None
        return resolver.analyze(self.analysis.report, chosen=self.analysis.entry_id)

    def _show_again(self, analysis: Analysis | None) -> None:
        """Put the result back under this page: after installing Wine, the file itself can run."""
        pages = self.win.pages()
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
            if launch_desktop(self.win, desktop_id):
                return
        self.win.toast(_("Installed; find it in the applications menu."))
