"""Preferences: source priority, AUR, history and file associations."""

from __future__ import annotations

from typing import cast

from gi.repository import Adw, GLib, Gtk

from ..core.settings import load_settings, save_settings
from ..i18n import _
from ..integrations import mime


class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(self, win) -> None:
        super().__init__(title=_("Preferences"))
        settings = load_settings()
        page = Adw.PreferencesPage(title=_("General"), icon_name="preferences-system-symbolic")
        self.add(page)

        sources = Adw.PreferencesGroup(title=_("Sources"), description=_("Safety checks stay the same whatever you choose."))
        self.flatpak = Adw.SwitchRow(
            title=_("Prefer Flatpak"),
            subtitle=_("Recommend Flathub before the system repositories"),
            active=settings["prefer_flatpak"],
        )
        self.aur = Adw.SwitchRow(
            title=_("Show AUR packages"), subtitle=_("Community packages, built on your computer"), active=settings["show_aur"]
        )
        sources.add(self.flatpak)
        sources.add(self.aur)
        page.add(sources)

        privacy = Adw.PreferencesGroup(title=_("Privacy"))
        self.keep = Adw.SwitchRow(
            title=_("Keep a history"),
            subtitle=_("File names, hashes and choices; stored only on this computer"),
            active=settings["keep_history"],
        )
        privacy.add(self.keep)
        page.add(privacy)

        assoc = Adw.PreferencesGroup(
            title=_("File associations"),
            description=_(
                "Opening a downloaded program or package (.exe, .msi, .deb, .rpm, AppImage, scripts…) in the "
                "file manager shows Big Trust Alt first. In the Big WindowMaker sessions this is already "
                "the default. Your previous choices are saved and come back when you turn this off."
            ),
        )
        self.assoc = Adw.SwitchRow(title=_("Open downloaded programs and packages with Big Trust Alt"))
        try:
            self.assoc.set_active(_associated())
        except mime.AssociationError as exc:
            self.assoc.set_subtitle(GLib.markup_escape_text(str(exc)))
            self.assoc.set_sensitive(False)
        assoc.add(self.assoc)
        page.add(assoc)

        for row, key in ((self.flatpak, "prefer_flatpak"), (self.aur, "show_aur"), (self.keep, "keep_history")):
            row.connect("notify::active", _save, key, win.app)
        self.assoc.connect("notify::active", _associate)


# The handlers find the dialog from their row: one that held the dialog would keep it alive after it closes.
def _dialog(row: Gtk.Widget) -> PreferencesDialog:
    return cast(PreferencesDialog, row.get_ancestor(PreferencesDialog))


def _refused(row: Adw.SwitchRow, handler, error: Exception) -> None:
    """Say why nothing was saved and put the switch back, without calling its `handler` again."""
    banner = Adw.Banner(title=_("Not saved: {error}").format(error=error), use_markup=False, revealed=True)
    cast(Adw.PreferencesPage, _dialog(row).get_visible_page()).set_banner(banner)

    def put_back() -> bool:
        row.handler_block_by_func(handler)
        row.set_active(not row.get_active())
        row.handler_unblock_by_func(handler)
        return GLib.SOURCE_REMOVE

    # Changed inside the handler, the row notifies after the block ends, and calls it again without end.
    GLib.idle_add(put_back)


def _save(row: Adw.SwitchRow, _pspec, key: str, app) -> None:
    try:
        save_settings({**load_settings(), key: row.get_active()})
    except OSError as exc:
        _refused(row, _save, exc)
    app.reload_preferences()


def _associated() -> bool:
    """Whether every type opens here, or those that associate() changed do: a new version may have added one."""
    ours = [mine for _type, _current, mine in mime.status()]
    return all(ours) or (any(ours) and bool(load_settings()["mime_backup"]))


def _associate(row: Adw.SwitchRow, _pspec) -> None:
    try:
        if row.get_active():
            text = _("File types associated: {n}").format(n=len(mime.associate()))
        else:
            text = _("File types restored: {n}").format(n=len(mime.dissociate()))
    except (mime.AssociationError, OSError) as exc:
        _refused(row, _associate, exc)
        return
    row.set_subtitle(text)
    _dialog(row).announce(text, Gtk.AccessibleAnnouncementPriority.MEDIUM)
