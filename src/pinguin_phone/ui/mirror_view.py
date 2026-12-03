"""Beginner-friendly screen mirroring & device connection view."""

from __future__ import annotations

import datetime
import threading
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from ..adb_client import restart_adb_server, take_screenshot  # noqa: E402
from ..i18n import t  # noqa: E402
from ..models import (  # noqa: E402
    AndroidDevice,
    DeviceSnapshot,
    DeviceState,
    MirrorOptions,
    MirrorQuality,
)
from ..scrcpy_runner import ScrcpySession  # noqa: E402
from ..sysdeps import setup_all_tools  # noqa: E402
from .dialogs import open_uri  # noqa: E402


class MirrorView(Gtk.ScrolledWindow):
    """Main tab for connecting an Android phone and launching screen mirroring."""

    def __init__(
        self,
        parent_window: Adw.ApplicationWindow,
        session: ScrcpySession,
        on_refresh_requested: Callable[[], None],
        on_toast: Callable[[str], None],
        on_open_support: Callable[[], None],
    ) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._parent = parent_window
        self._session = session
        self._on_refresh_requested = on_refresh_requested
        self._on_toast = on_toast
        self._on_open_support = on_open_support

        self._snapshot: Optional[DeviceSnapshot] = None
        self._selected_serial: Optional[str] = None
        self._is_setting_up = False

        clamp = Adw.Clamp(maximum_size=760, margin_top=18, margin_bottom=22, margin_start=18, margin_end=18)
        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        clamp.set_child(self._root)
        self.set_child(clamp)

        self._build_setup_card()
        self._build_device_card()
        self._build_mtp_card()
        self._build_mirror_action_card()
        self._build_options_group()
        self._build_tips_group()
        self._build_support_footer()

    def _build_setup_card(self) -> None:
        self._setup_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14, visible=False)
        self._setup_card.add_css_class("card")
        self._setup_card.add_css_class("hero-card")

        icon = Gtk.Image.new_from_icon_name("system-software-install-symbolic")
        icon.set_pixel_size(36)
        self._setup_card.append(icon)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        title = Gtk.Label(label=t("setup.banner_title"), xalign=0, wrap=True)
        title.add_css_class("title-4")
        text_box.append(title)

        self._setup_desc = Gtk.Label(label=t("setup.banner_body"), xalign=0, wrap=True)
        self._setup_desc.add_css_class("dim-label")
        text_box.append(self._setup_desc)
        self._setup_card.append(text_box)

        self._setup_btn = Gtk.Button(label=t("setup.install_all_btn"), valign=Gtk.Align.CENTER)
        self._setup_btn.add_css_class("suggested-action")
        self._setup_btn.add_css_class("pill")
        self._setup_btn.connect("clicked", self._on_setup_all)
        self._setup_card.append(self._setup_btn)

        self._root.append(self._setup_card)

    def _build_device_card(self) -> None:
        self._device_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._device_card.add_css_class("card")
        self._device_card.add_css_class("hero-card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._device_icon = Gtk.Image.new_from_icon_name("phone-symbolic")
        self._device_icon.set_pixel_size(40)
        top_row.append(self._device_icon)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True, valign=Gtk.Align.CENTER)
        self._device_title = Gtk.Label(label=t("device.scanning"), xalign=0, wrap=True)
        self._device_title.add_css_class("title-4")
        info_box.append(self._device_title)

        self._device_sub = Gtk.Label(label="", xalign=0, wrap=True, visible=False)
        self._device_sub.add_css_class("dim-label")
        info_box.append(self._device_sub)
        top_row.append(info_box)

        self._status_badge = Gtk.Label(label="", valign=Gtk.Align.CENTER, visible=False)
        self._status_badge.add_css_class("compat-pill")
        top_row.append(self._status_badge)

        refresh_btn = Gtk.Button(
            icon_name="view-refresh-symbolic",
            tooltip_text=t("device.refresh"),
            valign=Gtk.Align.CENTER,
        )
        refresh_btn.add_css_class("flat")
        refresh_btn.connect("clicked", lambda _b: self._on_refresh_requested())
        top_row.append(refresh_btn)

        self._device_card.append(top_row)

        # Beginner 3-step checklist shown when no ADB device is connected
        self._checklist_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, visible=False)
        self._checklist_box.set_margin_top(4)
        for key in ("device.step1", "device.step2", "device.step3"):
            lbl = Gtk.Label(label=t(key), xalign=0, wrap=True)
            lbl.add_css_class("dim-label")
            self._checklist_box.append(lbl)
        self._device_card.append(self._checklist_box)

        # Reset ADB button (shown when offline / troubleshooting)
        self._restart_btn = Gtk.Button(
            label=t("device.restart_adb"),
            halign=Gtk.Align.START,
            visible=False,
        )
        self._restart_btn.add_css_class("pill")
        self._restart_btn.connect("clicked", self._on_restart_adb)
        self._device_card.append(self._restart_btn)

        self._root.append(self._device_card)

    def _build_mtp_card(self) -> None:
        self._mtp_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, visible=False)
        self._mtp_card.add_css_class("card")
        self._mtp_card.add_css_class("hero-card")

        icon = Gtk.Image.new_from_icon_name("drive-removable-media-symbolic")
        icon.set_pixel_size(32)
        self._mtp_card.append(icon)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        title = Gtk.Label(label=t("device.mtp_title"), xalign=0, wrap=True)
        title.add_css_class("heading")
        text_box.append(title)
        body = Gtk.Label(label=t("device.mtp_body"), xalign=0, wrap=True)
        body.add_css_class("dim-label")
        text_box.append(body)
        self._mtp_card.append(text_box)

        self._mtp_btn = Gtk.Button(label=t("device.mtp_open_btn"), valign=Gtk.Align.CENTER)
        self._mtp_btn.add_css_class("pill")
        self._mtp_btn.connect("clicked", self._on_open_mtp)
        self._mtp_card.append(self._mtp_btn)

        self._root.append(self._mtp_card)

    def _build_mirror_action_card(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.FILL)
        box.add_css_class("card")
        box.add_css_class("progress-card")

        self._running_title = Gtk.Label(label=t("mirror.running_title"), wrap=True, visible=False)
        self._running_title.add_css_class("title-3")
        box.append(self._running_title)

        self._running_sub = Gtk.Label(label=t("mirror.running_subtitle"), wrap=True, visible=False)
        self._running_sub.add_css_class("dim-label")
        self._running_sub.set_justify(Gtk.Justification.CENTER)
        box.append(self._running_sub)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, halign=Gtk.Align.CENTER)

        self._start_btn = Gtk.Button(label=t("mirror.start_btn"))
        self._start_btn.add_css_class("suggested-action")
        self._start_btn.add_css_class("pill")
        self._start_btn.set_size_request(250, 44)
        self._start_btn.connect("clicked", self._on_start_mirror)
        btn_row.append(self._start_btn)

        self._stop_btn = Gtk.Button(label=t("mirror.stop_btn"), visible=False)
        self._stop_btn.add_css_class("destructive-action")
        self._stop_btn.add_css_class("pill")
        self._stop_btn.set_size_request(200, 44)
        self._stop_btn.connect("clicked", self._on_stop_mirror)
        btn_row.append(self._stop_btn)

        self._screenshot_btn = Gtk.Button(label=t("mirror.screenshot_btn"))
        self._screenshot_btn.add_css_class("pill")
        self._screenshot_btn.set_size_request(180, 44)
        self._screenshot_btn.connect("clicked", self._on_take_screenshot)
        btn_row.append(self._screenshot_btn)

        box.append(btn_row)
        self._root.append(box)

    def _build_options_group(self) -> None:
        group = Adw.PreferencesGroup(title=GLib.markup_escape_text(t("mirror.options_title")))

        qualities = Gtk.StringList.new([
            t("mirror.quality_smooth"),
            t("mirror.quality_high"),
            t("mirror.quality_low"),
        ])
        self._quality_row = Adw.ComboRow(
            title=GLib.markup_escape_text(t("mirror.quality_title")),
            subtitle=GLib.markup_escape_text(t("mirror.quality_subtitle")),
            model=qualities,
        )
        self._quality_row.set_selected(0)
        group.add(self._quality_row)

        self._switch_screen_off = Adw.SwitchRow(
            title=GLib.markup_escape_text(t("mirror.screen_off_title")),
            subtitle=GLib.markup_escape_text(t("mirror.screen_off_subtitle")),
            active=False,
        )
        group.add(self._switch_screen_off)

        self._switch_audio = Adw.SwitchRow(
            title=GLib.markup_escape_text(t("mirror.audio_title")),
            subtitle=GLib.markup_escape_text(t("mirror.audio_subtitle")),
            active=True,
        )
        group.add(self._switch_audio)

        self._switch_awake = Adw.SwitchRow(
            title=GLib.markup_escape_text(t("mirror.awake_title")),
            subtitle=GLib.markup_escape_text(t("mirror.awake_subtitle")),
            active=True,
        )
        group.add(self._switch_awake)

        self._root.append(group)

    def _build_tips_group(self) -> None:
        group = Adw.PreferencesGroup(title=GLib.markup_escape_text(t("mirror.tips_title")))
        tips = [
            ("input-mouse-symbolic", t("mirror.tip_mouse")),
            ("view-refresh-symbolic", t("mirror.tip_buttons")),
            ("input-keyboard-symbolic", t("mirror.tip_keys")),
            ("document-send-symbolic", t("mirror.tip_drop")),
        ]
        for icon_name, text in tips:
            row = Adw.ActionRow(title=GLib.markup_escape_text(text))
            row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))
            group.add(row)
        self._root.append(group)

    def _build_support_footer(self) -> None:
        btn = Gtk.Button(label=t("mirror.support_hint"), halign=Gtk.Align.CENTER)
        btn.add_css_class("flat")
        btn.add_css_class("support-subtle")
        btn.connect("clicked", lambda _b: self._on_open_support())
        self._root.append(btn)

    def active_device(self) -> Optional[AndroidDevice]:
        """Return the currently active READY device, if any."""
        if not self._snapshot:
            return None
        ready = [d for d in self._snapshot.devices if d.state == DeviceState.READY]
        if not ready:
            return None
        if self._selected_serial:
            for dev in ready:
                if dev.serial == self._selected_serial:
                    return dev
        return ready[0]

    def apply_snapshot(self, snapshot: DeviceSnapshot) -> None:
        """Update UI cards with the latest ADB / MTP / tool snapshot."""
        self._snapshot = snapshot

        # Tools setup card
        if not self._is_setting_up:
            self._setup_card.set_visible(not snapshot.tools.is_ready)

        # MTP fallback card (only needed if no READY ADB device is active)
        ready_devices = [d for d in snapshot.devices if d.state == DeviceState.READY]
        self._mtp_card.set_visible(bool(snapshot.mtp_mounts) and not ready_devices)

        self._status_badge.remove_css_class("compat-ok")
        self._status_badge.remove_css_class("compat-warn")

        if ready_devices:
            dev = self.active_device() or ready_devices[0]
            self._selected_serial = dev.serial
            self._device_title.set_label(dev.display_name)
            sub_parts = []
            if dev.android_version:
                sub_parts.append(t("device.android_ver", ver=dev.android_version))
            if dev.battery_level is not None:
                bkey = "device.battery_charging" if dev.battery_charging else "device.battery"
                sub_parts.append(t(bkey, level=dev.battery_level))
            self._device_sub.set_label(" · ".join(sub_parts))
            self._device_sub.set_visible(bool(sub_parts))
            self._status_badge.set_label(t("device.ready_badge"))
            self._status_badge.add_css_class("compat-ok")
            self._status_badge.set_visible(True)
            self._checklist_box.set_visible(False)
            self._restart_btn.set_visible(False)
        elif any(d.state == DeviceState.UNAUTHORIZED for d in snapshot.devices):
            self._device_title.set_label(t("device.unauth_title"))
            self._device_sub.set_label(t("device.unauth_subtitle"))
            self._device_sub.set_visible(True)
            self._status_badge.set_visible(False)
            self._checklist_box.set_visible(False)
            self._restart_btn.set_visible(True)
        elif any(d.state == DeviceState.OFFLINE for d in snapshot.devices):
            self._device_title.set_label(t("device.offline_title"))
            self._device_sub.set_label(t("device.offline_subtitle"))
            self._device_sub.set_visible(True)
            self._status_badge.set_visible(False)
            self._checklist_box.set_visible(False)
            self._restart_btn.set_visible(True)
        else:
            self._device_title.set_label(t("device.none_title"))
            self._device_sub.set_label(t("device.none_subtitle"))
            self._device_sub.set_visible(True)
            self._status_badge.set_visible(False)
            self._checklist_box.set_visible(True)
            self._restart_btn.set_visible(False)

        self._sync_mirror_buttons()

    def _sync_mirror_buttons(self) -> None:
        running = self._session.is_running
        ready = self.active_device() is not None
        tools_ok = bool(self._snapshot and self._snapshot.tools.is_ready)

        self._running_title.set_visible(running)
        self._running_sub.set_visible(running)
        self._start_btn.set_visible(not running)
        self._stop_btn.set_visible(running)

        self._start_btn.set_sensitive(ready and tools_ok and not running)
        self._screenshot_btn.set_sensitive(ready and bool(self._snapshot and self._snapshot.tools.adb_path))

    def _current_options(self) -> MirrorOptions:
        idx = self._quality_row.get_selected()
        if idx == 1:
            quality = MirrorQuality.HIGH
        elif idx == 2:
            quality = MirrorQuality.LOW_BANDWIDTH
        else:
            quality = MirrorQuality.SMOOTH

        return MirrorOptions(
            quality=quality,
            turn_screen_off=self._switch_screen_off.get_active(),
            forward_audio=self._switch_audio.get_active(),
            stay_awake=self._switch_awake.get_active(),
        )

    def _on_setup_all(self, _btn: Gtk.Button) -> None:
        if self._is_setting_up:
            return
        self._is_setting_up = True
        self._setup_btn.set_sensitive(False)
        self._setup_btn.set_label(t("setup.installing"))

        def on_progress(msg: str) -> None:
            GLib.idle_add(self._setup_desc.set_label, msg)

        def worker() -> None:
            ok, msg = setup_all_tools(on_progress=on_progress)
            GLib.idle_add(self._on_setup_finished, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_setup_finished(self, ok: bool, msg: str) -> bool:
        self._is_setting_up = False
        self._setup_btn.set_sensitive(True)
        self._setup_btn.set_label(t("setup.install_all_btn"))
        self._setup_desc.set_label(t("setup.banner_body"))
        self._on_toast(t("setup.done_toast") if ok else t("setup.failed_toast", error=msg))
        self._on_refresh_requested()
        return False

    def _on_restart_adb(self, _btn: Gtk.Button) -> None:
        def worker() -> None:
            restart_adb_server()
            GLib.idle_add(self._on_refresh_requested)

        threading.Thread(target=worker, daemon=True).start()

    def _on_open_mtp(self, _btn: Gtk.Button) -> None:
        if self._snapshot and self._snapshot.mtp_mounts:
            open_uri(self._parent, self._snapshot.mtp_mounts[0].uri)

    def _on_start_mirror(self, _btn: Gtk.Button) -> None:
        dev = self.active_device()
        if dev is None:
            return
        opts = self._current_options()
        try:
            self._session.start(dev, opts, on_ended=self._on_mirror_ended_bg)
        except Exception as exc:
            dlg = Adw.AlertDialog(heading=t("mirror.error_title"), body=str(exc))
            dlg.add_response("ok", "OK")
            dlg.present(self._parent)
        self._sync_mirror_buttons()

    def _on_mirror_ended_bg(self, rc: int, output: str) -> None:
        def ui_update() -> bool:
            self._sync_mirror_buttons()
            if rc not in (0, -15) and output.strip():
                dlg = Adw.AlertDialog(heading=t("mirror.error_title"), body=output.strip())
                dlg.add_response("ok", "OK")
                dlg.present(self._parent)
            return False

        GLib.idle_add(ui_update)

    def _on_stop_mirror(self, _btn: Gtk.Button) -> None:
        self._session.stop()
        self._sync_mirror_buttons()

    def _on_take_screenshot(self, _btn: Gtk.Button) -> None:
        dev = self.active_device()
        if dev is None:
            return
        self._screenshot_btn.set_sensitive(False)
        pics = Path.home() / "Pictures" / "PinguinPhone"
        if not (Path.home() / "Pictures").is_dir() and (Path.home() / "Bilder").is_dir():
            pics = Path.home() / "Bilder" / "PinguinPhone"
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        out_path = pics / f"Screenshot_{stamp}.png"

        def worker() -> None:
            try:
                saved = take_screenshot(dev.serial, out_path)
                GLib.idle_add(self._on_screenshot_done, saved, "")
            except Exception as exc:
                GLib.idle_add(self._on_screenshot_done, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_screenshot_done(self, saved: Optional[Path], error: str) -> bool:
        self._sync_mirror_buttons()
        if saved is not None:
            self._on_toast(t("mirror.screenshot_saved", name=saved.name))
            open_uri(self._parent, f"file://{saved.parent}")
        else:
            self._on_toast(t("files.transfer_error", error=error))
        return False
