"""Beginner-friendly wired file transfer view (ADB + MTP fallback)."""

from __future__ import annotations

import posixpath
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from ..adb_client import (  # noqa: E402
    delete_remote_entry,
    fetch_remote_preview_file,
    is_image_entry,
    list_remote_dir,
    make_remote_dir,
    normalize_remote_path,
    preview_cache_key,
    pull_entries,
    pull_remote_file_to_path,
    push_files,
    remote_path_exists,
)
from ..i18n import t  # noqa: E402
from ..models import AndroidDevice, DeviceSnapshot, DeviceState, RemoteFileEntry  # noqa: E402
from .dialogs import open_uri  # noqa: E402

THUMB_CACHE_DIR = Path.home() / ".cache" / "pinguin-phone" / "thumbs"
MAX_AUTO_THUMBS = 80
MAX_AUTO_THUMB_BYTES = 25 * 1024 * 1024


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    for unit in ("KB", "MB", "GB"):
        num_bytes_f = num_bytes / 1024.0
        if num_bytes_f < 1024.0 or unit == "GB":
            return f"{num_bytes_f:.1f} {unit}"
        num_bytes = int(num_bytes_f)
    return f"{num_bytes} B"


def _default_pc_download_dir() -> Path:
    dl = Path.home() / "Downloads"
    if not dl.is_dir() and (Path.home() / "Schreibtisch").is_dir():
        dl = Path.home() / "Downloads"
    target = dl / "PinguinPhone"
    return target


class FilesView(Gtk.Box):
    """Two-way wired Android file browser and drag-and-drop transfer tab."""

    def __init__(
        self,
        parent_window: Adw.ApplicationWindow,
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0, vexpand=True, hexpand=True)
        self._parent = parent_window
        self._on_toast = on_toast

        self._snapshot: Optional[DeviceSnapshot] = None
        self._active_serial: Optional[str] = None
        self._current_path: str = "/sdcard"
        self._all_entries: List[RemoteFileEntry] = []
        self._visible_entries: List[RemoteFileEntry] = []
        self._thumb_widgets: Dict[str, Gtk.Stack] = {}
        self._thumb_gen: int = 0
        self._is_busy = False

        self._stack = Gtk.Stack(vexpand=True, hexpand=True)
        self.append(self._stack)

        self._build_empty_state()
        self._build_browser_state()

    def _build_empty_state(self) -> None:
        self._empty_page = Adw.StatusPage(
            icon_name="folder-remote-symbolic",
            title=t("files.need_device_title"),
            description=t("files.need_device_body"),
        )
        self._empty_mtp_btn = Gtk.Button(label=t("device.mtp_open_btn"), halign=Gtk.Align.CENTER, visible=False)
        self._empty_mtp_btn.add_css_class("pill")
        self._empty_mtp_btn.add_css_class("suggested-action")
        self._empty_mtp_btn.connect("clicked", self._on_open_mtp)
        self._empty_page.set_child(self._empty_mtp_btn)
        self._stack.add_named(self._empty_page, "empty")

    def _build_browser_state(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.set_margin_top(12)
        outer.set_margin_bottom(14)
        outer.set_margin_start(16)
        outer.set_margin_end(16)

        # Quick-access folder pills
        quick_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        quick_scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            vscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        quick_scroll.set_child(quick_box)

        shortcuts = [
            ("files.quick_photos", "/sdcard/DCIM/Camera", "/sdcard/DCIM"),
            ("files.quick_downloads", "/sdcard/Download", "/sdcard"),
            ("files.quick_docs", "/sdcard/Documents", "/sdcard"),
            ("files.quick_pics", "/sdcard/Pictures", "/sdcard"),
            ("files.quick_root", "/sdcard", "/sdcard"),
        ]
        for key, primary, fallback in shortcuts:
            btn = Gtk.Button(label=t(key))
            btn.add_css_class("pill")
            btn.connect("clicked", lambda _b, p=primary, fb=fallback: self._navigate_shortcut(p, fb))
            quick_box.append(btn)
        outer.append(quick_scroll)

        # Navigation & search bar
        nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._up_btn = Gtk.Button(icon_name="go-up-symbolic", tooltip_text=t("files.up_btn"))
        self._up_btn.connect("clicked", self._on_up_clicked)
        nav_row.append(self._up_btn)

        self._path_lbl = Gtk.Label(label="/sdcard", xalign=0, hexpand=True, ellipsize=3)
        self._path_lbl.add_css_class("monospace")
        self._path_lbl.add_css_class("dim-label")
        nav_row.append(self._path_lbl)

        self._search_entry = Gtk.SearchEntry(placeholder_text=t("files.search_placeholder"))
        self._search_entry.set_size_request(210, -1)
        self._search_entry.connect("search-changed", lambda _e: self._render_entries())
        nav_row.append(self._search_entry)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=t("files.refresh_btn"))
        refresh_btn.connect("clicked", lambda _b: self.refresh_directory())
        nav_row.append(refresh_btn)
        outer.append(nav_row)

        # Action toolbar
        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self._upload_btn = Gtk.Button(label=t("files.upload_btn"))
        self._upload_btn.add_css_class("suggested-action")
        self._upload_btn.add_css_class("pill")
        self._upload_btn.connect("clicked", self._on_upload_clicked)
        act_row.append(self._upload_btn)

        self._download_btn = Gtk.Button(label=t("files.download_btn"))
        self._download_btn.add_css_class("pill")
        self._download_btn.connect("clicked", self._on_download_clicked)
        act_row.append(self._download_btn)

        self._mkdir_btn = Gtk.Button(label=t("files.new_folder_btn"))
        self._mkdir_btn.add_css_class("pill")
        self._mkdir_btn.connect("clicked", self._on_mkdir_clicked)
        act_row.append(self._mkdir_btn)

        self._delete_btn = Gtk.Button(label=t("files.delete_btn"))
        self._delete_btn.add_css_class("pill")
        self._delete_btn.connect("clicked", self._on_delete_clicked)
        act_row.append(self._delete_btn)

        spacer = Gtk.Box(hexpand=True)
        act_row.append(spacer)

        open_pc_btn = Gtk.Button(label=t("files.open_pc_btn"))
        open_pc_btn.add_css_class("flat")
        open_pc_btn.connect("clicked", self._on_open_pc_downloads)
        act_row.append(open_pc_btn)
        outer.append(act_row)

        # Progress bar (shown during uploads/downloads)
        self._progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, visible=False)
        self._progress_lbl = Gtk.Label(label="", xalign=0)
        self._progress_lbl.add_css_class("caption")
        self._progress_bar = Gtk.ProgressBar()
        self._progress_box.append(self._progress_lbl)
        self._progress_box.append(self._progress_bar)
        outer.append(self._progress_box)

        # File list with Drag & Drop support
        list_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        list_scroll.add_css_class("card")

        self._list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.MULTIPLE)
        self._list_box.add_css_class("boxed-list")
        self._empty_list_lbl = Gtk.Label(label=t("files.empty_folder"), margin_top=28, margin_bottom=28)
        self._empty_list_lbl.add_css_class("dim-label")
        self._list_box.set_placeholder(self._empty_list_lbl)

        dbl_click = Gtk.GestureClick(button=1)
        dbl_click.connect("pressed", self._on_row_double_click)
        self._list_box.add_controller(dbl_click)

        drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop_target.connect("drop", self._on_files_dropped)
        list_scroll.add_controller(drop_target)

        list_scroll.set_child(self._list_box)
        outer.append(list_scroll)

        drop_hint = Gtk.Label(label=t("files.drop_hint"), xalign=0, wrap=True)
        drop_hint.add_css_class("caption")
        drop_hint.add_css_class("dim-label")
        outer.append(drop_hint)

        self._stack.add_named(outer, "browser")

    def apply_snapshot(self, snapshot: DeviceSnapshot) -> None:
        """React to updated device connectivity."""
        self._snapshot = snapshot
        ready = [d for d in snapshot.devices if d.state == DeviceState.READY]
        if not ready:
            self._active_serial = None
            self._stack.set_visible_child_name("empty")
            self._empty_mtp_btn.set_visible(bool(snapshot.mtp_mounts))
            return

        serial = ready[0].serial
        changed = serial != self._active_serial
        self._active_serial = serial
        self._stack.set_visible_child_name("browser")
        if changed:
            self._current_path = "/sdcard"
            self.refresh_directory()

    def _on_open_mtp(self, _btn: Gtk.Button) -> None:
        if self._snapshot and self._snapshot.mtp_mounts:
            open_uri(self._parent, self._snapshot.mtp_mounts[0].uri)

    def _navigate_shortcut(self, primary: str, fallback: str) -> None:
        serial = self._active_serial
        if not serial:
            return

        def worker() -> None:
            target = primary if remote_path_exists(serial, primary) else fallback
            GLib.idle_add(self._set_path_and_refresh, target)

        threading.Thread(target=worker, daemon=True).start()

    def _set_path_and_refresh(self, path: str) -> bool:
        self._current_path = normalize_remote_path(path)
        self.refresh_directory()
        return False

    def _on_up_clicked(self, _btn: Gtk.Button) -> None:
        if self._current_path in ("/", "/sdcard"):
            return
        parent = posixpath.dirname(self._current_path.rstrip("/")) or "/sdcard"
        self._current_path = normalize_remote_path(parent)
        self.refresh_directory()

    def refresh_directory(self) -> None:
        serial = self._active_serial
        if not serial:
            return
        target = self._current_path
        self._path_lbl.set_label(target)
        self._up_btn.set_sensitive(target not in ("/", "/sdcard"))
        self._empty_list_lbl.set_label(t("files.loading"))

        def worker() -> None:
            try:
                norm, entries = list_remote_dir(serial, target)
                GLib.idle_add(self._on_dir_loaded, norm, entries, "")
            except Exception as exc:
                GLib.idle_add(self._on_dir_loaded, target, [], str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_dir_loaded(self, norm_path: str, entries: List[RemoteFileEntry], error: str) -> bool:
        self._current_path = norm_path
        self._path_lbl.set_label(norm_path)
        self._all_entries = entries
        self._empty_list_lbl.set_label(t("files.empty_folder"))
        if error:
            self._on_toast(t("files.transfer_error", error=error))
        self._render_entries()
        return False

    def _render_entries(self) -> None:
        self._thumb_gen += 1
        current_gen = self._thumb_gen
        self._thumb_widgets.clear()
        self._visible_entries.clear()

        child = self._list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list_box.remove(child)
            child = nxt

        query = self._search_entry.get_text().strip().lower()
        image_queue: List[RemoteFileEntry] = []
        for entry in self._all_entries:
            if query and query not in entry.name.lower():
                continue
            self._visible_entries.append(entry)
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(entry.name),
                subtitle=GLib.markup_escape_text(
                    entry.modified if entry.is_dir else f"{_format_size(entry.size)} · {entry.modified}".strip(" ·")
                ),
            )
            if entry.is_dir:
                row.add_prefix(Gtk.Image.new_from_icon_name("folder-symbolic"))
                badge = Gtk.Label(label=t("files.folder_badge"), valign=Gtk.Align.CENTER)
                badge.add_css_class("format-pill")
                row.add_suffix(badge)
            elif is_image_entry(entry):
                thumb_stack = Gtk.Stack(valign=Gtk.Align.CENTER)
                thumb_stack.set_size_request(44, 44)
                thumb_stack.add_css_class("thumb-box")
                thumb_stack.set_overflow(Gtk.Overflow.HIDDEN)

                fallback_icon = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
                fallback_icon.set_pixel_size(24)
                thumb_stack.add_named(fallback_icon, "icon")

                thumb_pic = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.COVER)
                thumb_pic.set_size_request(44, 44)
                thumb_stack.add_named(thumb_pic, "pic")
                thumb_stack.set_visible_child_name("icon")

                row.add_prefix(thumb_stack)
                self._thumb_widgets[entry.path] = thumb_stack
                image_queue.append(entry)

                preview_btn = Gtk.Button(
                    icon_name="view-reveal-symbolic",
                    tooltip_text=t("files.preview_btn"),
                    valign=Gtk.Align.CENTER,
                )
                preview_btn.add_css_class("flat")
                preview_btn.connect("clicked", lambda _b, e=entry: self._open_image_preview(e))
                row.add_suffix(preview_btn)
            else:
                row.add_prefix(Gtk.Image.new_from_icon_name("text-x-generic-symbolic"))

            row._remote_entry = entry  # type: ignore[attr-defined]
            self._list_box.append(row)

        if image_queue and self._active_serial:
            self._start_thumbnail_loader(self._active_serial, image_queue, current_gen)

    def _start_thumbnail_loader(
        self,
        serial: str,
        entries: List[RemoteFileEntry],
        gen: int,
    ) -> None:
        THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        limited = [e for e in entries if e.size <= MAX_AUTO_THUMB_BYTES][:MAX_AUTO_THUMBS]

        def worker() -> None:
            for entry in limited:
                if self._thumb_gen != gen:
                    return
                thumb_path = THUMB_CACHE_DIR / f"{preview_cache_key(serial, entry)}.png"
                if not thumb_path.is_file():
                    try:
                        with tempfile.TemporaryDirectory(prefix="pinguin-thumb-") as tmp:
                            ext = Path(entry.name).suffix.lower() or ".jpg"
                            raw_file = Path(tmp) / f"img{ext}"
                            pull_remote_file_to_path(serial, entry.path, raw_file)
                            _build_thumbnail_png(raw_file, thumb_path)
                    except Exception:
                        continue
                if self._thumb_gen != gen:
                    return
                if thumb_path.is_file():
                    GLib.idle_add(self._apply_thumbnail, gen, entry.path, thumb_path)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_thumbnail(self, gen: int, remote_path: str, thumb_path: Path) -> bool:
        if self._thumb_gen != gen:
            return False
        stack = self._thumb_widgets.get(remote_path)
        if stack is None:
            return False
        pic = stack.get_child_by_name("pic")
        if isinstance(pic, Gtk.Picture):
            pic.set_filename(str(thumb_path))
            stack.set_visible_child_name("pic")
        return False

    def _open_image_preview(self, entry: RemoteFileEntry) -> None:
        if not self._active_serial:
            return
        images = [e for e in self._visible_entries if is_image_entry(e)]
        if entry not in images:
            images = [entry]
        start_idx = images.index(entry)
        dlg = ImagePreviewDialog(
            self._parent,
            serial=self._active_serial,
            images=images,
            start_index=start_idx,
            on_toast=self._on_toast,
        )
        dlg.present(self._parent)

    def _on_row_double_click(self, _gesture: Gtk.GestureClick, n_press: int, _x: float, y: float) -> None:
        if n_press != 2:
            return
        row = self._list_box.get_row_at_y(int(y))
        if row is None:
            return
        entry: Optional[RemoteFileEntry] = getattr(row, "_remote_entry", None)
        if not entry:
            return
        if entry.is_dir:
            self._current_path = entry.path
            self._search_entry.set_text("")
            self.refresh_directory()
        elif is_image_entry(entry):
            self._open_image_preview(entry)

    def _selected_entries(self) -> List[RemoteFileEntry]:
        selected: List[RemoteFileEntry] = []
        for row in self._list_box.get_selected_rows():
            entry: Optional[RemoteFileEntry] = getattr(row, "_remote_entry", None)
            if entry is not None:
                selected.append(entry)
        return selected

    def _set_transfer_busy(self, busy: bool, text: str = "", fraction: float = 0.0) -> None:
        self._is_busy = busy
        self._upload_btn.set_sensitive(not busy)
        self._download_btn.set_sensitive(not busy)
        self._mkdir_btn.set_sensitive(not busy)
        self._delete_btn.set_sensitive(not busy)
        self._progress_box.set_visible(busy)
        if busy:
            self._progress_lbl.set_label(text)
            self._progress_bar.set_fraction(max(0.0, min(1.0, fraction)))

    def _on_upload_clicked(self, _btn: Gtk.Button) -> None:
        if self._is_busy or not self._active_serial:
            return
        dlg = Gtk.FileDialog(title=t("files.pick_upload_title"))
        dlg.open_multiple(self._parent, None, self._on_upload_picked)

    def _on_upload_picked(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            model = dialog.open_multiple_finish(res)
        except GLib.Error:
            return
        paths: List[Path] = []
        for idx in range(model.get_n_items()):
            gfile = model.get_item(idx)
            if gfile and gfile.get_path():
                paths.append(Path(gfile.get_path()))
        if paths:
            self._start_upload(paths)

    def _on_files_dropped(self, _target: Gtk.DropTarget, value: object, _x: float, _y: float) -> bool:
        if self._is_busy or not self._active_serial:
            return False
        if isinstance(value, Gdk.FileList):
            paths = [Path(f.get_path()) for f in value.get_files() if f.get_path()]
            if paths:
                self._start_upload(paths)
                return True
        return False

    def _start_upload(self, local_paths: List[Path]) -> None:
        serial = self._active_serial
        if not serial:
            return
        dest_dir = self._current_path
        self._set_transfer_busy(True, t("files.uploading", name=local_paths[0].name), 0.05)

        def on_prog(name: str, frac: Optional[float]) -> None:
            if name:
                GLib.idle_add(
                    self._set_transfer_busy,
                    True,
                    t("files.uploading", name=name),
                    frac or 0.0,
                )

        def worker() -> None:
            try:
                sent, errors = push_files(serial, local_paths, dest_dir, on_progress=on_prog)
                GLib.idle_add(self._on_upload_done, sent, errors)
            except Exception as exc:
                GLib.idle_add(self._on_upload_done, 0, [str(exc)])

        threading.Thread(target=worker, daemon=True).start()

    def _on_upload_done(self, sent: int, errors: List[str]) -> bool:
        self._set_transfer_busy(False)
        if sent > 0:
            self._on_toast(t("files.upload_done", count=sent))
            self.refresh_directory()
        if errors:
            self._on_toast(t("files.transfer_error", error=errors[0]))
        return False

    def _on_download_clicked(self, _btn: Gtk.Button) -> None:
        if self._is_busy or not self._active_serial:
            return
        selected = self._selected_entries()
        if not selected:
            self._on_toast(t("files.select_hint"))
            return
        serial = self._active_serial
        dest_dir = _default_pc_download_dir()
        remote_paths = [e.path for e in selected]
        self._set_transfer_busy(True, t("files.downloading", name=selected[0].name), 0.05)

        def on_prog(name: str, frac: Optional[float]) -> None:
            if name:
                GLib.idle_add(
                    self._set_transfer_busy,
                    True,
                    t("files.downloading", name=name),
                    frac or 0.0,
                )

        def worker() -> None:
            try:
                pulled, errors = pull_entries(serial, remote_paths, dest_dir, on_progress=on_prog)
                GLib.idle_add(self._on_download_done, pulled, dest_dir, errors)
            except Exception as exc:
                GLib.idle_add(self._on_download_done, 0, dest_dir, [str(exc)])

        threading.Thread(target=worker, daemon=True).start()

    def _on_download_done(self, pulled: int, dest_dir: Path, errors: List[str]) -> bool:
        self._set_transfer_busy(False)
        if pulled > 0:
            self._on_toast(t("files.download_done", count=pulled, dest=str(dest_dir)))
        if errors:
            self._on_toast(t("files.transfer_error", error=errors[0]))
        return False

    def _on_mkdir_clicked(self, _btn: Gtk.Button) -> None:
        if not self._active_serial:
            return
        dlg = Adw.AlertDialog(heading=t("files.new_folder_title"))
        entry = Gtk.Entry(placeholder_text=t("files.new_folder_label"))
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", t("files.cancel_btn"))
        dlg.add_response("create", t("files.create_btn"))
        dlg.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("create")
        dlg.connect("response", lambda _d, resp: self._handle_mkdir_response(resp, entry.get_text()))
        dlg.present(self._parent)

    def _handle_mkdir_response(self, resp: str, raw_name: str) -> None:
        if resp != "create" or not self._active_serial:
            return
        name = raw_name.strip()
        if not name:
            return
        serial = self._active_serial
        parent_dir = self._current_path

        def worker() -> None:
            try:
                make_remote_dir(serial, parent_dir, name)
                GLib.idle_add(self._on_mkdir_done, name, "")
            except Exception as exc:
                GLib.idle_add(self._on_mkdir_done, name, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_mkdir_done(self, name: str, error: str) -> bool:
        if error:
            self._on_toast(t("files.transfer_error", error=error))
        else:
            self._on_toast(t("files.folder_created", name=name))
            self.refresh_directory()
        return False

    def _on_delete_clicked(self, _btn: Gtk.Button) -> None:
        if not self._active_serial:
            return
        selected = self._selected_entries()
        if not selected:
            self._on_toast(t("files.select_hint"))
            return
        names = ", ".join(e.name for e in selected[:3])
        if len(selected) > 3:
            names += f" (+{len(selected) - 3})"

        dlg = Adw.AlertDialog(
            heading=t("files.delete_title"),
            body=t("files.delete_body", name=names),
        )
        dlg.add_response("cancel", t("files.cancel_btn"))
        dlg.add_response("delete", t("files.delete_confirm"))
        dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _d, resp: self._handle_delete_response(resp, selected, names))
        dlg.present(self._parent)

    def _handle_delete_response(self, resp: str, entries: List[RemoteFileEntry], label: str) -> None:
        if resp != "delete" or not self._active_serial:
            return
        serial = self._active_serial

        def worker() -> None:
            errors: List[str] = []
            for entry in entries:
                try:
                    delete_remote_entry(serial, entry.path)
                except Exception as exc:
                    errors.append(str(exc))
            GLib.idle_add(self._on_delete_done, label, errors)

        threading.Thread(target=worker, daemon=True).start()

    def _on_delete_done(self, label: str, errors: List[str]) -> bool:
        if errors:
            self._on_toast(t("files.transfer_error", error=errors[0]))
        else:
            self._on_toast(t("files.deleted_toast", name=label))
            self.refresh_directory()
        return False

    def _on_open_pc_downloads(self, _btn: Gtk.Button) -> None:
        dest = _default_pc_download_dir()
        dest.mkdir(parents=True, exist_ok=True)
        open_uri(self._parent, f"file://{dest}")


def _build_thumbnail_png(source_image: Path, dest_png: Path) -> None:
    """Create a 96px thumbnail PNG respecting EXIF orientation when possible."""
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(source_image), 96, 96, True)
        if pixbuf is not None:
            oriented = pixbuf.apply_embedded_orientation()
            if oriented is not None:
                pixbuf = oriented
            pixbuf.savev(str(dest_png), "png", [], [])
            return
    except Exception:
        pass

    # Fallback via Gdk.Texture (supports HEIC/AVIF via glycin on modern Fedora)
    texture = Gdk.Texture.new_from_filename(str(source_image))
    texture.save_to_png(str(dest_png))


class ImagePreviewDialog(Adw.Dialog):
    """Large image preview lightbox with previous/next browsing and 1-click PC save."""

    def __init__(
        self,
        parent_window: Adw.ApplicationWindow,
        serial: str,
        images: List[RemoteFileEntry],
        start_index: int,
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__(title="", content_width=840, content_height=680)
        self._parent = parent_window
        self._serial = serial
        self._images = images
        self._index = max(0, min(start_index, len(images) - 1))
        self._on_toast = on_toast
        self._load_gen = 0
        self._current_local_file: Optional[Path] = None

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()

        self._prev_btn = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text=t("files.preview_prev"))
        self._prev_btn.connect("clicked", lambda _b: self._step(-1))
        header.pack_start(self._prev_btn)

        self._next_btn = Gtk.Button(icon_name="go-next-symbolic", tooltip_text=t("files.preview_next"))
        self._next_btn.connect("clicked", lambda _b: self._step(1))
        header.pack_start(self._next_btn)

        self._title_lbl = Gtk.Label(label="", ellipsize=3)
        self._title_lbl.add_css_class("heading")
        header.set_title_widget(self._title_lbl)

        self._save_btn = Gtk.Button(label=t("files.download_btn"))
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.add_css_class("pill")
        self._save_btn.connect("clicked", self._on_save_to_pc)
        header.pack_end(self._save_btn)

        toolbar.add_top_bar(header)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True, hexpand=True)
        content_box.set_margin_top(10)
        content_box.set_margin_bottom(12)
        content_box.set_margin_start(14)
        content_box.set_margin_end(14)

        self._view_stack = Gtk.Stack(vexpand=True, hexpand=True)

        loading_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        spinner = Gtk.Spinner(spinning=True)
        spinner.set_size_request(36, 36)
        loading_box.append(spinner)
        loading_box.append(Gtk.Label(label=t("files.preview_loading")))
        self._view_stack.add_named(loading_box, "loading")

        self._picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN, vexpand=True, hexpand=True)
        self._view_stack.add_named(self._picture, "image")

        self._error_lbl = Gtk.Label(label="", wrap=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self._error_lbl.add_css_class("dim-label")
        self._view_stack.add_named(self._error_lbl, "error")

        content_box.append(self._view_stack)

        self._meta_lbl = Gtk.Label(label="", xalign=0.5)
        self._meta_lbl.add_css_class("caption")
        self._meta_lbl.add_css_class("dim-label")
        content_box.append(self._meta_lbl)

        toolbar.set_content(content_box)
        self.set_child(toolbar)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        self._load_current()

    def _on_key_pressed(self, _ctrl: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Left:
            self._step(-1)
            return True
        if keyval == Gdk.KEY_Right:
            self._step(1)
            return True
        return False

    def _step(self, delta: int) -> None:
        nxt = self._index + delta
        if 0 <= nxt < len(self._images):
            self._index = nxt
            self._load_current()

    def _load_current(self) -> None:
        entry = self._images[self._index]
        self._load_gen += 1
        gen = self._load_gen
        self._current_local_file = None

        self.set_title(entry.name)
        self._title_lbl.set_label(entry.name)
        self._prev_btn.set_sensitive(self._index > 0)
        self._next_btn.set_sensitive(self._index < len(self._images) - 1)
        self._save_btn.set_sensitive(False)

        counter = t("files.preview_counter", index=self._index + 1, total=len(self._images))
        meta = f"{counter} · {_format_size(entry.size)}"
        if entry.modified:
            meta += f" · {entry.modified}"
        self._meta_lbl.set_label(meta)
        self._view_stack.set_visible_child_name("loading")

        def worker() -> None:
            try:
                local_path = fetch_remote_preview_file(self._serial, entry)
                GLib.idle_add(self._on_loaded, gen, local_path, "")
            except Exception as exc:
                GLib.idle_add(self._on_loaded, gen, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, gen: int, local_path: Optional[Path], error: str) -> bool:
        if gen != self._load_gen:
            return False
        if local_path is not None and local_path.is_file():
            self._current_local_file = local_path
            self._picture.set_filename(str(local_path))
            self._view_stack.set_visible_child_name("image")
            self._save_btn.set_sensitive(True)
        else:
            self._error_lbl.set_label(t("files.preview_error", error=error))
            self._view_stack.set_visible_child_name("error")
        return False

    def _on_save_to_pc(self, _btn: Gtk.Button) -> None:
        entry = self._images[self._index]
        dest_dir = _default_pc_download_dir()
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / entry.name
        if self._current_local_file and self._current_local_file.is_file():
            shutil.copy2(self._current_local_file, dest_file)
            self._on_toast(t("files.download_done", count=1, dest=str(dest_dir)))
            return

        self._save_btn.set_sensitive(False)

        def worker() -> None:
            try:
                pulled, errors = pull_entries(self._serial, [entry.path], dest_dir)
                GLib.idle_add(self._on_save_done, pulled, dest_dir, errors)
            except Exception as exc:
                GLib.idle_add(self._on_save_done, 0, dest_dir, [str(exc)])

        threading.Thread(target=worker, daemon=True).start()

    def _on_save_done(self, pulled: int, dest_dir: Path, errors: List[str]) -> bool:
        self._save_btn.set_sensitive(True)
        if pulled > 0:
            self._on_toast(t("files.download_done", count=pulled, dest=str(dest_dir)))
        if errors:
            self._on_toast(t("files.transfer_error", error=errors[0]))
        return False
