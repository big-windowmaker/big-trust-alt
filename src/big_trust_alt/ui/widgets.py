"""Widgets and small actions the window's pages share."""

from __future__ import annotations

import threading
import traceback
from collections.abc import Callable
from typing import Any, TYPE_CHECKING, cast

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from ..core.messages import PROVIDER_NAMES, action_text, relation_text
from ..core.model import Analysis, Option, OptionKind
from ..i18n import _

if TYPE_CHECKING:
    from .window import Window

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
RUN_KINDS = {OptionKind.RUN_WINE, OptionKind.RUN_BOTTLES, OptionKind.RUN_NATIVE, OptionKind.RUN_JAVA}


def label(text: str, *classes: str, wrap: bool = True, xalign: float = 0, selectable: bool = False) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=xalign, wrap=wrap, selectable=selectable)
    widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if xalign == 0.5:
        widget.set_justify(Gtk.Justification.CENTER)
    for css in classes:
        widget.add_css_class(css)
    return widget


def check_button(text: str) -> Gtk.CheckButton:
    """A check button whose text wraps, which Gtk.CheckButton's own label does not."""
    button = Gtk.CheckButton(child=label(text))
    button.update_property([Gtk.AccessibleProperty.LABEL], [text])
    return button


def text_button(text: str, *classes: str, **properties: Any) -> Gtk.Button:
    """A button whose text wraps between words, so that a long translation does not widen the window."""
    button = Gtk.Button(label=text, **properties)
    for css in classes:
        button.add_css_class(css)
    text_label = cast(Gtk.Label, button.get_child())
    text_label.set_wrap(len(text) > 12)  # a short one stays whole: Japanese breaks between any two characters
    text_label.set_justify(Gtk.Justification.CENTER)
    return button


def badge(text: str, css: str) -> Gtk.Label:
    return Gtk.Label(label=text, css_classes=["badge", css], valign=Gtk.Align.CENTER, wrap=True)


def icon(name: str, size: int, fallback: str = "application-x-executable") -> Gtk.Image:
    display = Gdk.Display.get_default()
    theme = Gtk.IconTheme.get_for_display(display) if display else None
    chosen = name if name and theme and theme.has_icon(name) else fallback
    image = Gtk.Image.new_from_icon_name(chosen)
    image.set_pixel_size(size)
    image.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
    return image


def focus_shown(widget: Gtk.Widget) -> bool:
    """Focus `widget`, unless another page covers its own: Enter would press a button nobody sees."""
    view = widget.get_ancestor(Adw.NavigationView)
    if view and view.get_visible_page() == widget.get_ancestor(Adw.NavigationPage):
        widget.grab_focus()
    return GLib.SOURCE_REMOVE


def in_background(work: Callable[[], Any], done: Callable[[Any], None], name: str) -> None:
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


def launch_desktop(win: Gtk.Window, desktop_id: str) -> bool:
    try:
        info = Gio.DesktopAppInfo.new(desktop_id)
        return bool(info and info.launch([], win.get_display().get_app_launch_context()))
    except GLib.Error, TypeError:  # PyGObject raises TypeError for an id that is not installed
        return False


def announce(widget: Gtk.Widget, text: str) -> None:
    """Have a screen reader say `text`."""
    # GTK 4.24 crashes here with the context it uses when there is no accessibility service.
    context = widget.get_at_context()
    if context and context.__gtype__.name != "GtkTestATContext":
        widget.announce(text, Gtk.AccessibleAnnouncementPriority.MEDIUM)


def open_link(win: Window, uri: str, done: Callable[[str], None] = lambda _outcome: None) -> None:
    """Open `uri` in its program; `done` gets the outcome as the history names it."""

    def finish(launcher: Gtk.UriLauncher, result: Gio.AsyncResult) -> None:
        try:
            launcher.launch_finish(result)
        except GLib.Error as exc:
            if exc.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                done("cancelled")
                return
            win.tell(_("Could not open the link."))
            done("failed")
        else:
            done("launched")

    Gtk.UriLauncher.new(uri).launch(win, None, finish)


def option_row(win: Window, opt: Option, analysis: Analysis | None) -> Adw.ActionRow:
    subtitle = " · ".join(x for x in (relation_text(opt.relation), opt.source_label) if x)
    if not opt.available:
        subtitle += "\n" + opt.unavailable_reason
    elif opt.note:
        subtitle += "\n" + opt.note
    row = Adw.ActionRow(title=GLib.markup_escape_text(opt.title), subtitle=GLib.markup_escape_text(subtitle))
    row.add_prefix(icon(opt.icon, 32, KIND_ICON[opt.kind]))
    suffix = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
    if opt.experimental:
        suffix.append(badge(_("Experimental"), "compat"))
    button = text_button(action_text(opt.kind), sensitive=opt.available)
    button.connect("clicked", lambda *_: win.activate_option(opt, analysis))
    button.update_property([Gtk.AccessibleProperty.LABEL], [f"{action_text(opt.kind)} {opt.title}"])
    suffix.append(button)
    row.add_suffix(suffix)
    row.set_activatable_widget(button)
    return row


def add_not_consulted(box: Gtk.Box, providers: list[str]) -> None:
    if providers:
        names = ", ".join(PROVIDER_NAMES.get(p, p) for p in providers)
        box.append(label(_("Not consulted (offline or unavailable): {names}").format(names=names), "dim-label", "caption"))
