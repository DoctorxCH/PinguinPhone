"""Main Libadwaita window and application entrypoint for PinguinPhone."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .. import (  # noqa: E402
    APP_ID,
    APP_NAME,
    AUTHOR_NAME,
    DONATE_URL,
    ISSUES_URL,
    REPO_URL,
    __version__,
)
from ..adb_client import get_device_snapshot  # noqa: E402
from ..i18n import (  # noqa: E402
    available_languages_detailed,
    get_language,
    get_language_flag,
    set_language,
    t,
)
from ..models import DeviceSnapshot  # noqa: E402
from ..scrcpy_runner import ScrcpySession  # noqa: E402
from .dialogs import BugReportDialog, SetupDialog, SupportDialog  # noqa: E402
from .files_view import FilesView  # noqa: E402
from .mirror_view import MirrorView  # noqa: E402
from .suite_dialog import PinguinAppsDialog, add_escaped_about_links  # noqa: E402

APP_CSS = """
.hero-card {
    border-radius: 16px;
    padding: 16px 18px;
}
.progress-card {
    border-radius: 18px;
    padding: 22px 24px;
}
.format-pill {
    background-color: alpha(@window_fg_color, 0.08);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 0.82em;
    font-weight: 600;
}
.compat-pill {
    border-radius: 999px;
    padding: 3px 11px;
    font-size: 0.82em;
    font-weight: 600;
}
.compat-ok {
    background-color: alpha(@success_color, 0.16);
    color: @success_color;
}
.compat-warn {
    background-color: alpha(@warning_color, 0.18);
    color: @warning_color;
}
.lang-pill {
    font-weight: 600;
    padding-left: 8px;
    padding-right: 8px;
}
.qr-frame {
    background: #ffffff;
    border-radius: 14px;
    padding: 10px;
}
.support-subtle {
    font-size: 0.85em;
    opacity: 0.72;
}
.support-subtle:hover {
    opacity: 1.0;
}
.thumb-box {
    border-radius: 8px;
    background-color: alpha(@window_fg_color, 0.06);
}
"""


class PinguinPhoneWindow(Adw.ApplicationWindow):
    """Top-level PinguinPhone window with Mirror & Files tabs."""

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME, default_width=860, default_height=740)
        self.set_icon_name(APP_ID)
        self._session = ScrcpySession()
        self._poll_in_flight = False
        self._last_snapshot: Optional[DeviceSnapshot] = None

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)
        self._build_contents()

        self.connect("close-request", self._on_close_request)
        self.refresh_devices()
        GLib.timeout_add_seconds(3, self._on_poll_timer)

    def _build_contents(self) -> None:
        toolbar_view = Adw.ToolbarView()

        self._view_stack = Adw.ViewStack()
        self._mirror_view = MirrorView(
            self,
            session=self._session,
            on_refresh_requested=self.refresh_devices,
            on_toast=self._show_toast,
            on_open_support=self.open_support,
        )
        self._files_view = FilesView(
            self,
            on_toast=self._show_toast,
        )

        self._view_stack.add_titled_with_icon(
            self._mirror_view,
            "mirror",
            t("nav.mirror"),
            "phone-symbolic",
        )
        self._view_stack.add_titled_with_icon(
            self._files_view,
            "files",
            t("nav.files"),
            "folder-symbolic",
        )

        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher(stack=self._view_stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        header.pack_end(self._build_main_menu_button())
        header.pack_end(self._build_bug_button())
        header.pack_end(self._build_suite_button())
        header.pack_end(self._build_language_button())

        toolbar_view.add_top_bar(header)
        toolbar_view.set_content(self._view_stack)
        self._toast_overlay.set_child(toolbar_view)

        if self._last_snapshot is not None:
            self._apply_snapshot(self._last_snapshot)

    def _build_language_button(self) -> Gtk.MenuButton:
        current_code = get_language()
        current_flag = get_language_flag(current_code)

        btn = Gtk.MenuButton(tooltip_text=t("menu.language"))
        btn.add_css_class("flat")
        btn.add_css_class("lang-pill")
        btn.set_label(f"{current_flag} {current_code.upper()}")

        popover = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        pop_box.set_margin_top(6)
        pop_box.set_margin_bottom(6)
        pop_box.set_margin_start(6)
        pop_box.set_margin_end(6)

        for code, flag, name in available_languages_detailed():
            row_btn = Gtk.Button()
            row_btn.add_css_class("flat")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            inner.append(Gtk.Label(label=flag))
            inner.append(Gtk.Label(label=name, xalign=0, hexpand=True))
            if code == current_code:
                inner.append(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            row_btn.set_child(inner)
            row_btn.connect("clicked", lambda _b, c=code, p=popover: self._select_language(c, p))
            pop_box.append(row_btn)

        popover.set_child(pop_box)
        btn.set_popover(popover)
        return btn

    def _select_language(self, code: str, popover: Gtk.Popover) -> None:
        popover.popdown()
        app = self.get_application()
        if app is not None:
            app.activate_action("set-language", GLib.Variant.new_string(code))

    def _build_bug_button(self) -> Gtk.Button:
        btn = Gtk.Button(
            icon_name="mail-send-symbolic",
            tooltip_text=t("menu.report_bug"),
        )
        btn.add_css_class("flat")
        btn.connect("clicked", lambda _b: self.open_bug_report())
        return btn

    def _build_suite_button(self) -> Gtk.Button:
        btn = Gtk.Button(
            icon_name="view-app-grid-symbolic",
            tooltip_text=t("suite.menu"),
        )
        btn.add_css_class("flat")
        btn.connect("clicked", lambda _b: self.open_suite())
        return btn

    def _build_main_menu_button(self) -> Gtk.MenuButton:
        menu = Gio.Menu()
        menu.append(t("menu.setup"), "app.setup")
        menu.append(t("suite.menu"), "app.suite")
        menu.append(t("menu.report_bug"), "app.report-bug")
        support_sec = Gio.Menu()
        support_sec.append(t("menu.support"), "app.support")
        support_sec.append(t("menu.about"), "app.about")
        menu.append_section(None, support_sec)
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu_btn.set_menu_model(menu)
        return menu_btn

    def refresh_devices(self) -> None:
        """Scan ADB and MTP devices asynchronously."""
        if self._poll_in_flight:
            return
        self._poll_in_flight = True

        def worker() -> None:
            try:
                snap = get_device_snapshot()
            except Exception as exc:
                snap = DeviceSnapshot(error=str(exc))
            GLib.idle_add(self._on_snapshot_ready, snap)

        threading.Thread(target=worker, daemon=True).start()

    def _on_snapshot_ready(self, snap: DeviceSnapshot) -> bool:
        self._poll_in_flight = False
        self._last_snapshot = snap
        self._apply_snapshot(snap)
        return False

    def _apply_snapshot(self, snap: DeviceSnapshot) -> None:
        self._mirror_view.apply_snapshot(snap)
        self._files_view.apply_snapshot(snap)

    def _on_poll_timer(self) -> bool:
        if self.is_visible():
            self.refresh_devices()
        return True

    def _on_close_request(self, _window: Gtk.Window) -> bool:
        self._session.stop()
        return False

    def open_setup(self) -> None:
        dlg = SetupDialog(self, on_toast=self._show_toast, on_changed=self.refresh_devices)
        dlg.present(self)

    def open_bug_report(self) -> None:
        dlg = BugReportDialog(self, on_toast=self._show_toast)
        dlg.present(self)

    def open_support(self) -> None:
        dlg = SupportDialog(self)
        dlg.present(self)

    def open_suite(self) -> None:
        dlg = PinguinAppsDialog(self)
        dlg.present(self)

    def rebuild_ui(self) -> None:
        """Refresh UI strings in place when language changes."""
        current_tab = self._view_stack.get_visible_child_name() or "mirror"
        self._build_contents()
        self._view_stack.set_visible_child_name(current_tab)

    def _show_toast(self, text: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast(title=text))


class PinguinPhoneApp(Adw.Application):
    """Libadwaita application for PinguinPhone."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID)
        self._window: Optional[PinguinPhoneWindow] = None

    def do_startup(self) -> None:
        GLib.set_prgname(APP_ID)
        if GLib.get_application_name() != APP_NAME:
            GLib.set_application_name(APP_NAME)
        Adw.Application.do_startup(self)
        self._load_css_and_icons()

        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self._on_about)
        self.add_action(about_action)

        setup_action = Gio.SimpleAction.new("setup", None)
        setup_action.connect("activate", lambda _a, _p: self._window.open_setup() if self._window else None)
        self.add_action(setup_action)

        bug_action = Gio.SimpleAction.new("report-bug", None)
        bug_action.connect("activate", lambda _a, _p: self._window.open_bug_report() if self._window else None)
        self.add_action(bug_action)

        support_action = Gio.SimpleAction.new("support", None)
        support_action.connect("activate", lambda _a, _p: self._window.open_support() if self._window else None)
        self.add_action(support_action)

        suite_action = Gio.SimpleAction.new("suite", None)
        suite_action.connect("activate", lambda _a, _p: self._window.open_suite() if self._window else None)
        self.add_action(suite_action)

        lang_action = Gio.SimpleAction.new_stateful(
            "set-language",
            GLib.VariantType.new("s"),
            GLib.Variant.new_string(get_language()),
        )
        lang_action.connect("activate", self._on_set_language)
        self.add_action(lang_action)

    def _load_css_and_icons(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            display,
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        repo_icons = Path(__file__).resolve().parents[3] / "data" / "icons"
        if repo_icons.is_dir():
            theme = Gtk.IconTheme.get_for_display(display)
            theme.add_search_path(str(repo_icons))

    def do_activate(self) -> None:
        if self._window is None:
            self._window = PinguinPhoneWindow(self)
        self._window.present()

    def _on_set_language(self, action: Gio.SimpleAction, param: GLib.Variant) -> None:
        code = param.get_string()
        set_language(code)
        action.set_state(GLib.Variant.new_string(get_language()))
        if self._window is not None:
            self._window.rebuild_ui()

    def _on_about(self, _action: Gio.SimpleAction, _param: object) -> None:
        dlg = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=__version__,
            developer_name=AUTHOR_NAME,
            developers=[AUTHOR_NAME],
            copyright=f"© 2026 {AUTHOR_NAME}",
            license_type=Gtk.License.MIT_X11,
            comments=t("about.comments"),
            website=REPO_URL,
            issue_url=ISSUES_URL,
        )
        dlg.add_link(t("about.donate_link"), DONATE_URL)
        add_escaped_about_links(dlg)
        if self._window is not None:
            dlg.present(self._window)
