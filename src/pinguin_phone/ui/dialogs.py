"""Modal dialogs for tool setup, bug reporting, and Buy Me a Coffee support."""

from __future__ import annotations

import threading
import urllib.parse
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .. import DONATE_URL, ISSUES_URL  # noqa: E402
from ..i18n import t  # noqa: E402
from ..sysdeps import (  # noqa: E402
    collect_system_info,
    get_tool_status,
    install_adb_on_demand,
    install_scrcpy_on_demand,
)


def open_uri(window: Gtk.Window, uri: str) -> None:
    """Open a URI or local folder via Gtk.UriLauncher with Gio fallback."""
    try:
        launcher = Gtk.UriLauncher(uri=uri)
        launcher.launch(window, None, None)
    except Exception:
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except Exception:
            pass


class SetupDialog(Adw.PreferencesDialog):
    """Manage and install adb and scrcpy tools on demand."""

    def __init__(
        self,
        parent_window: Adw.ApplicationWindow,
        on_toast: Optional[Callable[[str], None]] = None,
        on_changed: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(title=t("setup.title"), content_width=540, content_height=400)
        self._parent = parent_window
        self._on_toast = on_toast
        self._on_changed = on_changed
        self._rows: list[Gtk.Widget] = []

        page = Adw.PreferencesPage()
        self.add(page)

        self._group = Adw.PreferencesGroup(
            title=GLib.markup_escape_text(t("setup.title")),
            description=GLib.markup_escape_text(t("setup.banner_body")),
        )
        page.add(self._group)
        self._populate()

    def _populate(self) -> None:
        for row in self._rows:
            self._group.remove(row)
        self._rows.clear()

        status = get_tool_status()
        items = [
            ("adb", t("setup.adb_title"), t("setup.adb_desc"), bool(status.adb_path), status.adb_version),
            ("scrcpy", t("setup.scrcpy_title"), t("setup.scrcpy_desc"), bool(status.scrcpy_path), status.scrcpy_version),
        ]

        for key, title, desc, installed, detail in items:
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(title),
                subtitle=GLib.markup_escape_text(f"{desc}\n{detail}" if detail else desc),
            )
            badge = Gtk.Label(
                label=t("setup.status_ok") if installed else t("setup.status_missing"),
                valign=Gtk.Align.CENTER,
            )
            badge.add_css_class("compat-pill")
            badge.add_css_class("compat-ok" if installed else "compat-warn")
            row.add_suffix(badge)

            if not installed:
                btn = Gtk.Button(label=t("setup.install_one_btn"), valign=Gtk.Align.CENTER)
                btn.add_css_class("suggested-action")
                btn.add_css_class("pill")
                btn.connect("clicked", lambda b, k=key: self._install_one(k, b))
                row.add_suffix(btn)

            self._group.add(row)
            self._rows.append(row)

    def _install_one(self, key: str, btn: Gtk.Button) -> None:
        btn.set_sensitive(False)
        btn.set_label(t("setup.installing"))

        def worker() -> None:
            if key == "adb":
                ok, msg = install_adb_on_demand()
            else:
                ok, msg = install_scrcpy_on_demand()
            GLib.idle_add(self._on_done, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_done(self, ok: bool, msg: str) -> bool:
        self._populate()
        if self._on_changed:
            self._on_changed()
        if self._on_toast:
            self._on_toast(t("setup.done_toast") if ok else t("setup.failed_toast", error=msg))
        return False


class BugReportDialog(Adw.Dialog):
    """Contact / Bug Report form opening GitHub Issues or copying to clipboard."""

    def __init__(
        self,
        parent_window: Adw.ApplicationWindow,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(title=t("bug.title"), content_width=560, content_height=600)
        self._parent = parent_window
        self._on_toast = on_toast
        self._sysinfo_text = collect_system_info()

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=540, margin_top=16, margin_bottom=20, margin_start=18, margin_end=18)
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        clamp.set_child(vbox)
        scroll.set_child(clamp)
        toolbar.set_content(scroll)
        self.set_child(toolbar)

        sub_lbl = Gtk.Label(label=t("bug.subtitle"), xalign=0, wrap=True)
        sub_lbl.add_css_class("dim-label")
        vbox.append(sub_lbl)

        form_group = Adw.PreferencesGroup()
        self._categories = [
            t("bug.cat_usb"),
            t("bug.cat_mirror"),
            t("bug.cat_files"),
            t("bug.cat_other"),
        ]
        self._combo_cat = Adw.ComboRow(
            title=GLib.markup_escape_text(t("bug.category")),
            model=Gtk.StringList.new(self._categories),
        )
        form_group.add(self._combo_cat)

        self._entry_subject = Adw.EntryRow(title=GLib.markup_escape_text(t("bug.subject")))
        form_group.add(self._entry_subject)
        vbox.append(form_group)

        desc_lbl = Gtk.Label(label=t("bug.description"), xalign=0, wrap=True)
        desc_lbl.add_css_class("heading")
        vbox.append(desc_lbl)

        self._desc_buffer = Gtk.TextBuffer()
        desc_view = Gtk.TextView(buffer=self._desc_buffer, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        desc_view.set_margin_top(10)
        desc_view.set_margin_bottom(10)
        desc_view.set_margin_start(10)
        desc_view.set_margin_end(10)
        desc_scroll = Gtk.ScrolledWindow(min_content_height=130)
        desc_scroll.add_css_class("card")
        desc_scroll.set_child(desc_view)
        vbox.append(desc_scroll)

        diag_group = Adw.PreferencesGroup()
        self._switch_sysinfo = Adw.SwitchRow(
            title=GLib.markup_escape_text(t("bug.attach_sysinfo")),
            active=True,
        )
        diag_group.add(self._switch_sysinfo)
        vbox.append(diag_group)

        sys_lbl = Gtk.Label(label=self._sysinfo_text, xalign=0, wrap=True, selectable=True)
        sys_lbl.add_css_class("monospace")
        sys_lbl.add_css_class("caption")
        expander = Gtk.Expander(label="System Info")
        expander.set_child(sys_lbl)
        vbox.append(expander)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.END)
        btn_row.set_margin_top(6)

        copy_btn = Gtk.Button(label=t("bug.copy"))
        copy_btn.add_css_class("pill")
        copy_btn.connect("clicked", self._on_copy)
        btn_row.append(copy_btn)

        gh_btn = Gtk.Button(label=t("bug.open_github"))
        gh_btn.add_css_class("suggested-action")
        gh_btn.add_css_class("pill")
        gh_btn.connect("clicked", self._on_github)
        btn_row.append(gh_btn)
        vbox.append(btn_row)

    def _compose_report(self) -> tuple[str, str]:
        cat_idx = self._combo_cat.get_selected()
        cat = self._categories[cat_idx] if 0 <= cat_idx < len(self._categories) else "Bug"
        subj = self._entry_subject.get_text().strip()
        start, end = self._desc_buffer.get_bounds()
        desc = self._desc_buffer.get_text(start, end, False).strip()

        title = f"[{cat}] {subj}".strip() if subj else f"[{cat}] PinguinPhone Report"
        parts = [f"### Category\n{cat}"]
        if desc:
            parts.append(f"### Description\n{desc}")
        if self._switch_sysinfo.get_active():
            parts.append(f"### System Information\n{self._sysinfo_text}")
        return title, "\n\n".join(parts)

    def _has_content(self) -> bool:
        subj = self._entry_subject.get_text().strip()
        start, end = self._desc_buffer.get_bounds()
        desc = self._desc_buffer.get_text(start, end, False).strip()
        if not subj and not desc:
            dlg = Adw.AlertDialog(heading=t("bug.title"), body=t("bug.empty_error"))
            dlg.add_response("ok", "OK")
            dlg.present(self._parent)
            return False
        return True

    def _on_github(self, _btn: Gtk.Button) -> None:
        if not self._has_content():
            return
        title, body = self._compose_report()
        url = (
            f"{ISSUES_URL}/new?"
            f"title={urllib.parse.quote(title)}&"
            f"body={urllib.parse.quote(body)}"
        )
        open_uri(self._parent, url)
        self.close()

    def _on_copy(self, _btn: Gtk.Button) -> None:
        title, body = self._compose_report()
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(f"# {title}\n\n{body}\n")
        if self._on_toast:
            self._on_toast(t("bug.copied_toast"))


class SupportDialog(Adw.Dialog):
    """Tasteful Buy Me a Coffee dialog with QR code and direct browser link."""

    def __init__(self, parent_window: Adw.ApplicationWindow) -> None:
        super().__init__(title=t("support.title"), content_width=380, content_height=450)
        self._parent = parent_window

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=340, margin_top=18, margin_bottom=20, margin_start=18, margin_end=18)
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, halign=Gtk.Align.CENTER)
        clamp.set_child(vbox)
        scroll.set_child(clamp)
        toolbar.set_content(scroll)
        self.set_child(toolbar)

        body_lbl = Gtk.Label(label=t("support.body"), wrap=True, justify=Gtk.Justification.CENTER)
        body_lbl.add_css_class("dim-label")
        vbox.append(body_lbl)

        qr_path = Path(__file__).resolve().parents[1] / "assets" / "buymeacoffee_qr.png"
        if qr_path.is_file():
            qr_frame = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            qr_frame.add_css_class("qr-frame")
            qr_pic = Gtk.Picture.new_for_filename(str(qr_path))
            qr_pic.set_size_request(180, 180)
            qr_pic.set_can_shrink(True)
            qr_pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            qr_frame.append(qr_pic)
            vbox.append(qr_frame)

        cap_lbl = Gtk.Label(label=t("support.qr_caption"), wrap=True, justify=Gtk.Justification.CENTER)
        cap_lbl.add_css_class("caption")
        cap_lbl.add_css_class("dim-label")
        vbox.append(cap_lbl)

        open_btn = Gtk.Button(label=t("support.open_btn"), halign=Gtk.Align.CENTER)
        open_btn.add_css_class("pill")
        open_btn.add_css_class("suggested-action")
        open_btn.connect("clicked", lambda _b: open_uri(self._parent, DONATE_URL))
        vbox.append(open_btn)
