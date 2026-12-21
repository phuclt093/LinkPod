"""LinkPod — Ứng dụng GTK3 tải video & âm thanh siêu tốc từ mọi trang web (YouTube, Facebook, TikTok, HLS...)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from . import ROOT_DIR, __version__  # noqa: E402
from .bridge import LinkPodBridgeServer  # noqa: E402
from .config import load_config, load_history, save_config, save_history  # noqa: E402
from .engine import (  # noqa: E402
    COOKIES_BROWSERS,
    QUALITY_PRESETS,
    DownloadTask,
    build_ytdlp_args,
    detect_platform,
    ensure_ytdlp,
    extract_urls,
    find_ytdlp,
    has_ffmpeg,
    parse_progress_line,
    probe_video_info,
)
from .updater import DOWNLOAD_PAGE, download_deb, fetch_latest_release, install_deb  # noqa: E402


def _sym_icon(name: str, size: Gtk.IconSize = Gtk.IconSize.MENU) -> Gtk.Image:
    return Gtk.Image.new_from_icon_name(name, size)


class LinkPodWindow(Gtk.ApplicationWindow):
    def __init__(self, app: "LinkPodApplication", initial_urls: Optional[List[str]] = None) -> None:
        super().__init__(application=app, title="LinkPod")
        self.app_ref = app
        self.config = load_config()
        self.tasks: List[DownloadTask] = []
        self._task_lock = threading.Lock()
        self._procs: Dict[str, subprocess.Popen] = {}
        self._row_widgets: Dict[str, Dict[str, Any]] = {}
        self._dl_sem = threading.Semaphore(int(self.config.get("max_concurrent") or 3))

        self.set_default_size(860, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.get_style_context().add_class("lp-window")

        try:
            gs = Gtk.Settings.get_default()
            if gs is not None:
                gs.set_property("gtk-application-prefer-dark-theme", True)
        except Exception:
            pass

        icon_path = ROOT_DIR / "assets" / "linkpod-icon.svg"
        self.logo_pb: Optional[GdkPixbuf.Pixbuf] = None
        if icon_path.is_file():
            try:
                self.set_icon_from_file(str(icon_path))
                self.logo_pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon_path), 24, 24, True)
            except Exception:
                pass

        self._load_saved_history()
        self._build_ui()
        self._rebuild_task_list()
        self._refresh_engine_status()

        # Khởi chạy cầu nối cục bộ 127.0.0.1:17890 cho Web LinkPod & Browser Extension
        self._bridge = LinkPodBridgeServer(
            on_enqueue=self._bridge_enqueue,
            on_list_tasks=self._bridge_list_tasks,
            on_open_folder=self._bridge_open_folder,
            on_cancel=self._bridge_cancel,
        )
        if not self._bridge.start():
            self._set_status("Không mở được cầu nối cổng 17890. Kiểm tra LinkPod có đang chạy ở cửa sổ khác không.")

        if initial_urls:
            self.url_buf.set_text("\n".join(initial_urls))

        self.connect("delete-event", self._on_close)

    def _load_saved_history(self) -> None:
        for item in load_history()[:40]:
            try:
                self.tasks.append(
                    DownloadTask(
                        task_id=str(item.get("task_id") or uuid.uuid4().hex[:10]),
                        url=str(item.get("url") or ""),
                        title=str(item.get("title") or item.get("url") or ""),
                        platform=str(item.get("platform") or detect_platform(str(item.get("url") or ""))),
                        quality=str(item.get("quality") or "best_mp4"),
                        status=str(item.get("status") or "done"),
                        progress=1.0 if item.get("status") == "done" else 0.0,
                        size_text=str(item.get("size_text") or ""),
                        filepath=str(item.get("filepath") or ""),
                        created_at=float(item.get("created_at") or time.time()),
                    )
                )
            except Exception:
                continue

    def _persist_history(self) -> None:
        data = [
            {
                "task_id": t.task_id,
                "url": t.url,
                "title": t.title,
                "platform": t.platform,
                "quality": t.quality,
                "status": t.status if t.status in ("done", "failed", "cancelled") else "done",
                "size_text": t.size_text,
                "filepath": t.filepath,
                "created_at": t.created_at,
            }
            for t in self.tasks
            if t.status in ("done", "failed", "cancelled")
        ]
        save_history(data)

    def _build_ui(self) -> None:
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.get_style_context().add_class("lp-header")

        brand_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if self.logo_pb is not None:
            brand_box.pack_start(Gtk.Image.new_from_pixbuf(self.logo_pb), False, False, 0)
        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        lbl_b = Gtk.Label(label=f"LinkPod v{__version__}")
        lbl_b.set_xalign(0.0)
        lbl_b.get_style_context().add_class("lp-brand-title")
        lbl_s = Gtk.Label(label="Tải video 1,000+ trang web · Miễn phí · Không quảng cáo")
        lbl_s.set_xalign(0.0)
        lbl_s.get_style_context().add_class("lp-brand-sub")
        title_col.pack_start(lbl_b, False, False, 0)
        title_col.pack_start(lbl_s, False, False, 0)
        brand_box.pack_start(title_col, False, False, 0)
        hb.pack_start(brand_box)

        btn_upd_engine = Gtk.Button(label="Cập nhật yt-dlp")
        btn_upd_engine.get_style_context().add_class("lp-btn-secondary")
        btn_upd_engine.set_tooltip_text("Cập nhật lõi tải video yt-dlp mới nhất (1 chạm)")
        btn_upd_engine.connect("clicked", lambda _b: self._update_ytdlp_async())
        hb.pack_end(btn_upd_engine)

        btn_upd_app = Gtk.Button(label="Cập nhật App")
        btn_upd_app.get_style_context().add_class("lp-btn-secondary")
        btn_upd_app.set_tooltip_text("Kiểm tra phiên bản mới của LinkPod")
        btn_upd_app.connect("clicked", lambda _b: self._check_app_updates())
        hb.pack_end(btn_upd_app)

        self.set_titlebar(hb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_border_width(14)
        root.pack_start(body, True, True, 0)

        # ---- 1. KHỐI NHẬP LINK & TÙY CHỌN ----
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("lp-card")
        body.pack_start(card, False, False, 0)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_in = Gtk.Label(label="Dán đường dẫn video (hỗ trợ YouTube, Facebook, TikTok, Instagram, X, Bilibili, .mp4/.m3u8 — mỗi dòng 1 link):")
        lbl_in.set_xalign(0.0)
        lbl_in.set_ellipsize(Pango.EllipsizeMode.END)
        lbl_in.get_style_context().add_class("lp-section-title")
        top_row.pack_start(lbl_in, True, True, 0)

        btn_paste = Gtk.Button(label="Dán link")
        btn_paste.get_style_context().add_class("lp-btn-secondary")
        btn_paste.connect("clicked", lambda _b: self._paste_clipboard())
        btn_clear_in = Gtk.Button(label="Xóa")
        btn_clear_in.get_style_context().add_class("lp-btn-secondary")
        btn_clear_in.connect("clicked", lambda _b: (self.url_buf.set_text(""), self.preview_box.hide()))
        top_row.pack_end(btn_clear_in, False, False, 0)
        top_row.pack_end(btn_paste, False, False, 0)
        card.pack_start(top_row, False, False, 0)

        in_scroll = Gtk.ScrolledWindow()
        in_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        in_scroll.set_min_content_height(64)
        in_scroll.set_max_content_height(100)
        in_scroll.get_style_context().add_class("lp-input-wrap")
        self.url_view = Gtk.TextView()
        self.url_view.set_wrap_mode(Gtk.WrapMode.CHAR)
        self.url_buf = self.url_view.get_buffer()
        in_scroll.add(self.url_view)
        card.pack_start(in_scroll, False, False, 0)

        # Hộp xem trước thông tin video sau khi bấm Phân tích
        self.preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.preview_box.get_style_context().add_class("lp-preview-box")
        self.preview_box.set_no_show_all(True)
        self.lbl_preview_title = Gtk.Label(xalign=0.0)
        self.lbl_preview_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl_preview_title.get_style_context().add_class("lp-row-title")
        self.lbl_preview_meta = Gtk.Label(xalign=0.0)
        self.lbl_preview_meta.set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl_preview_meta.get_style_context().add_class("lp-muted")
        self.preview_box.pack_start(self.lbl_preview_title, False, False, 0)
        self.preview_box.pack_start(self.lbl_preview_meta, False, False, 0)
        card.pack_start(self.preview_box, False, False, 0)

        # Hàng tùy chọn Chất lượng + Cookie + Nút hành động
        opts_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.combo_quality = Gtk.ComboBoxText()
        cur_q = str(self.config.get("quality", "best_mp4"))
        q_idx = 0
        for i, (qid, qlabel) in enumerate(QUALITY_PRESETS):
            self.combo_quality.append(qid, qlabel)
            if qid == cur_q:
                q_idx = i
        self.combo_quality.set_active(q_idx)
        self.combo_quality.connect("changed", self._on_opts_changed)
        opts_row.pack_start(self.combo_quality, True, True, 0)

        self.combo_cookies = Gtk.ComboBoxText()
        cur_ck = str(self.config.get("cookies_browser", "none"))
        ck_idx = 0
        for i, (cid, clabel) in enumerate(COOKIES_BROWSERS):
            self.combo_cookies.append(cid, clabel)
            if cid == cur_ck:
                ck_idx = i
        self.combo_cookies.set_active(ck_idx)
        self.combo_cookies.set_tooltip_text("Dùng cookie trình duyệt để tải video riêng tư hoặc cần đăng nhập")
        self.combo_cookies.connect("changed", self._on_opts_changed)
        opts_row.pack_start(self.combo_cookies, False, False, 0)

        btn_probe = Gtk.Button(label="Phân tích link")
        btn_probe.get_style_context().add_class("lp-btn-secondary")
        btn_probe.connect("clicked", lambda _b: self._probe_first_url())
        opts_row.pack_start(btn_probe, False, False, 0)

        btn_dl = Gtk.Button(label="Tải xuống ngay")
        btn_dl.get_style_context().add_class("lp-btn-primary")
        btn_dl.connect("clicked", lambda _b: self._start_downloads_from_input())
        opts_row.pack_end(btn_dl, False, False, 0)
        card.pack_start(opts_row, False, False, 0)

        # Hàng Checkbox + Thư mục lưu
        sub_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.chk_subs = Gtk.CheckButton(label="Tải kèm phụ đề (VI/EN .srt)")
        self.chk_subs.set_active(bool(self.config.get("download_subtitles", False)))
        self.chk_subs.connect("toggled", self._on_opts_changed)
        self.chk_playlist = Gtk.CheckButton(label="Cho phép tải cả Playlist")
        self.chk_playlist.set_active(bool(self.config.get("allow_playlist", False)))
        self.chk_playlist.connect("toggled", self._on_opts_changed)
        sub_row.pack_start(self.chk_subs, False, False, 0)
        sub_row.pack_start(self.chk_playlist, False, False, 0)

        self.lbl_dir = Gtk.Label(xalign=1.0)
        self.lbl_dir.set_ellipsize(Pango.EllipsizeMode.START)
        self.lbl_dir.get_style_context().add_class("lp-muted")
        self._sync_dir_label()
        sub_row.pack_start(self.lbl_dir, True, True, 0)

        btn_pick_dir = Gtk.Button(label="Đổi thư mục…")
        btn_pick_dir.get_style_context().add_class("lp-btn-secondary")
        btn_pick_dir.connect("clicked", lambda _b: self._choose_download_dir())
        btn_open_dir = Gtk.Button(label="Mở thư mục")
        btn_open_dir.get_style_context().add_class("lp-btn-secondary")
        btn_open_dir.connect("clicked", lambda _b: self._open_save_dir())
        sub_row.pack_end(btn_open_dir, False, False, 0)
        sub_row.pack_end(btn_pick_dir, False, False, 0)
        card.pack_start(sub_row, False, False, 0)

        # ---- 2. DANH SÁCH HÀNG ĐỢI & LỊCH SỬ TẢI XUỐNG ----
        list_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_q = Gtk.Label(label="Hàng đợi & Lịch sử tải xuống (nhấp đúp mở video · chuột phải mở thư mục/tải lại/xóa)")
        lbl_q.set_xalign(0.0)
        lbl_q.get_style_context().add_class("lp-section-title")
        list_hdr.pack_start(lbl_q, True, True, 0)

        btn_clear_done = Gtk.Button(label="Xóa mục đã xong")
        btn_clear_done.get_style_context().add_class("lp-btn-secondary")
        btn_clear_done.connect("clicked", lambda _b: self._clear_finished())
        list_hdr.pack_end(btn_clear_done, False, False, 0)
        body.pack_start(list_hdr, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        scroll.add(self.list_box)
        body.pack_start(scroll, True, True, 0)

        # ---- 3. THANH TRẠNG THÁI ----
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        status_bar.get_style_context().add_class("lp-status-bar")
        self.lbl_status = Gtk.Label(label="Sẵn sàng", xalign=0.0)
        self.lbl_engine = Gtk.Label(label="", xalign=1.0)
        status_bar.pack_start(self.lbl_status, True, True, 0)
        status_bar.pack_end(self.lbl_engine, False, False, 0)
        root.pack_end(status_bar, False, False, 0)

    def _get_save_dir(self) -> Path:
        d = Path(self.config.get("download_dir") or (Path.home() / "Downloads" / "LinkPod")).expanduser()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _sync_dir_label(self) -> None:
        self.lbl_dir.set_text(f"Lưu vào: {self._get_save_dir()}")

    def _set_status(self, msg: str) -> None:
        GLib.idle_add(self.lbl_status.set_text, msg)

    def _refresh_engine_status(self) -> None:
        yt = find_ytdlp()
        ff = has_ffmpeg()
        yt_s = "yt-dlp: Sẵn sàng" if yt else "yt-dlp: Sẽ tự tải khi bấm Tải"
        ff_s = "ffmpeg: Có (gộp 4K/MP3)" if ff else "ffmpeg: Chưa có (tải luồng đơn)"
        self.lbl_engine.set_text(f"{yt_s}  ·  {ff_s}")

    def _on_opts_changed(self, *_args) -> None:
        self.config["quality"] = self.combo_quality.get_active_id() or "best_mp4"
        self.config["cookies_browser"] = self.combo_cookies.get_active_id() or "none"
        self.config["download_subtitles"] = bool(self.chk_subs.get_active())
        self.config["allow_playlist"] = bool(self.chk_playlist.get_active())
        save_config(self.config)

    def _paste_clipboard(self) -> None:
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        txt = cb.wait_for_text() or ""
        if txt.strip():
            cur = self.url_buf.get_text(self.url_buf.get_start_iter(), self.url_buf.get_end_iter(), False).strip()
            new_txt = f"{cur}\n{txt.strip()}" if cur else txt.strip()
            self.url_buf.set_text(new_txt)
            self._set_status("Đã dán liên kết từ bộ nhớ tạm.")

    def _choose_download_dir(self) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Chọn thư mục lưu video LinkPod",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Chọn thư mục này", Gtk.ResponseType.OK)
        try:
            dlg.set_current_folder(str(self._get_save_dir()))
        except Exception:
            pass
        resp = dlg.run()
        chosen = dlg.get_filename() if resp == Gtk.ResponseType.OK else None
        dlg.destroy()
        if chosen and os.path.isdir(chosen):
            self.config["download_dir"] = chosen
            save_config(self.config)
            self._sync_dir_label()
            self._set_status(f"Đã đổi thư mục lưu: {chosen}")

    def _open_save_dir(self) -> None:
        try:
            subprocess.Popen(["xdg-open", str(self._get_save_dir())])
        except Exception as exc:
            self._set_status(f"Không mở được thư mục: {exc}")

    def _reveal_file(self, filepath: str) -> None:
        p = Path(filepath).expanduser() if filepath else self._get_save_dir()
        if p.is_file():
            uri = p.resolve().as_uri()
            try:
                r = subprocess.run(
                    [
                        "gdbus", "call", "--session",
                        "--dest", "org.freedesktop.FileManager1",
                        "--object-path", "/org/freedesktop/FileManager1",
                        "--method", "org.freedesktop.FileManager1.ShowItems",
                        f"['{uri}']", "",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2.5,
                )
                if r.returncode == 0:
                    return
            except Exception:
                pass
            subprocess.Popen(["xdg-open", str(p.parent)])
        elif p.parent.is_dir():
            subprocess.Popen(["xdg-open", str(p.parent)])
        else:
            self._open_save_dir()

    def _open_file(self, task: DownloadTask) -> None:
        if not task.filepath or not Path(task.filepath).exists():
            self._set_status("Tệp không còn tồn tại trên máy.")
            return
        try:
            subprocess.Popen(["xdg-open", task.filepath])
        except Exception as exc:
            self._set_status(f"Không mở được tệp: {exc}")

    def _delete_file(self, task: DownloadTask) -> None:
        if task.filepath and Path(task.filepath).exists():
            trashed = False
            try:
                r = subprocess.run(["gio", "trash", task.filepath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                trashed = (r.returncode == 0)
            except Exception:
                trashed = False
            if not trashed:
                try:
                    os.remove(task.filepath)
                except OSError as exc:
                    self._set_status(f"Không xóa được tệp: {exc}")
                    return
        self._remove_task(task)
        self._set_status(f"Đã xóa tệp: {task.title}")

    def _probe_first_url(self) -> None:
        raw = self.url_buf.get_text(self.url_buf.get_start_iter(), self.url_buf.get_end_iter(), False)
        urls = extract_urls(raw)
        if not urls:
            self._set_status("Hãy dán ít nhất 1 đường dẫn video hợp lệ (http/https).")
            return
        url = urls[0]
        cookies = self.combo_cookies.get_active_id() or "none"
        self._set_status(f"Đang phân tích liên kết ({detect_platform(url)})…")

        def _work() -> None:
            ok, info = probe_video_info(url, cookies_browser=cookies)

            def _ui() -> bool:
                self._refresh_engine_status()
                if ok:
                    res_list = ", ".join(f"{h}p" for h in info.get("heights") or []) or "Tự động"
                    meta = f"{info.get('platform')} · {info.get('uploader') or 'Không rõ kênh'}"
                    if info.get("duration"):
                        meta += f" · Thời lượng: {info['duration']}"
                    meta += f" · Độ phân giải: {res_list}"
                    self.lbl_preview_title.set_text(info.get("title") or url)
                    self.lbl_preview_meta.set_text(meta)
                    self.preview_box.show_all()
                    self.preview_box.show()
                    self._set_status("Phân tích xong! Chọn chất lượng rồi bấm Tải xuống ngay.")
                else:
                    self._set_status(f"Lỗi phân tích: {info.get('error', 'Không rõ lỗi')}")
                return False

            GLib.idle_add(_ui)

        threading.Thread(target=_work, daemon=True).start()

    def _start_downloads_from_input(self) -> None:
        raw = self.url_buf.get_text(self.url_buf.get_start_iter(), self.url_buf.get_end_iter(), False)
        urls = extract_urls(raw)
        if not urls:
            self._set_status("Chưa có liên kết hợp lệ để tải.")
            return
        quality = self.combo_quality.get_active_id() or "best_mp4"
        cookies = self.combo_cookies.get_active_id() or "none"
        subs = bool(self.chk_subs.get_active())
        playlist = bool(self.chk_playlist.get_active())

        for url in urls:
            self._enqueue_download(url, quality, subs, playlist, cookies)
        self.url_buf.set_text("")
        self.preview_box.hide()
        self._set_status(f"Đã thêm {len(urls)} liên kết vào hàng đợi tải xuống.")

    def _enqueue_download(self, url: str, quality: str, subs: bool, playlist: bool, cookies: str) -> DownloadTask:
        task = DownloadTask(
            task_id=uuid.uuid4().hex[:10],
            url=url,
            title=url,
            platform=detect_platform(url),
            quality=quality,
            status="queued",
        )
        self.tasks.insert(0, task)
        self._rebuild_task_list()
        threading.Thread(
            target=self._run_download_task,
            args=(task, subs, playlist, cookies),
            daemon=True,
        ).start()
        return task

    def _bridge_enqueue(self, url: str, quality: str, subs: bool, playlist: bool, cookies: str) -> Dict[str, Any]:
        evt = threading.Event()
        holder: Dict[str, Any] = {}

        def _do() -> bool:
            t = self._enqueue_download(url, quality, subs, playlist, cookies)
            self._set_status(f"Đã nhận link từ Web/Extension: {t.platform}")
            holder["task_id"] = t.task_id
            holder["platform"] = t.platform
            evt.set()
            return False

        GLib.idle_add(_do)
        evt.wait(timeout=5.0)
        return holder

    def _bridge_list_tasks(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for t in list(self.tasks)[:30]:
            out.append(
                {
                    "task_id": t.task_id,
                    "url": t.url,
                    "title": t.title,
                    "platform": t.platform,
                    "quality": t.quality,
                    "status": t.status,
                    "progress": round(float(t.progress or 0.0), 4),
                    "speed": t.speed,
                    "eta": t.eta,
                    "size_text": t.size_text,
                    "filepath": t.filepath,
                    "error": t.error,
                }
            )
        return out

    def _bridge_open_folder(self, task_id: str) -> bool:
        for t in list(self.tasks):
            if t.task_id == task_id and t.filepath:
                GLib.idle_add(self._reveal_file, t.filepath)
                return True
        return False

    def _bridge_cancel(self, task_id: str) -> bool:
        for t in list(self.tasks):
            if t.task_id == task_id:
                GLib.idle_add(self._cancel_task, t)
                return True
        return False

    def _run_download_task(self, task: DownloadTask, subs: bool, playlist: bool, cookies: str) -> None:
        with self._dl_sem:
            if task.status == "cancelled":
                return
            ok, ytdlp_bin = ensure_ytdlp(on_progress=lambda m: self._set_status(m))
            GLib.idle_add(self._refresh_engine_status)
            with self._task_lock:
                if task.status == "cancelled":
                    return
                if not ok:
                    task.status = "failed"
                    task.error = ytdlp_bin
                    GLib.idle_add(self._update_task_row, task)
                    return

                task.status = "downloading"
            GLib.idle_add(self._update_task_row, task)

            out_dir = self._get_save_dir()
            cmd = build_ytdlp_args(
                ytdlp_bin=ytdlp_bin,
                url=task.url,
                output_dir=out_dir,
                quality=task.quality,
                download_subtitles=subs,
                allow_playlist=playlist,
                cookies_browser=cookies,
            )
            try:
                with self._task_lock:
                    if task.status == "cancelled":
                        return
                    proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                    )
                    self._procs[task.task_id] = proc
                last_err = ""
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    if task.status == "cancelled":
                        break
                    line = raw_line.strip()
                    if not line:
                        continue
                    parsed = parse_progress_line(line)
                    if parsed:
                        ptype = parsed["type"]
                        if ptype == "progress":
                            task.progress = parsed["progress"]
                            task.speed = parsed["speed"]
                            task.eta = parsed["eta"]
                            if parsed["size"]:
                                task.size_text = parsed["size"]
                            GLib.idle_add(self._update_task_row, task)
                        elif ptype == "merging":
                            with self._task_lock:
                                if task.status == "cancelled":
                                    break
                                task.status = "merging"
                            task.progress = 0.99
                            GLib.idle_add(self._update_task_row, task)
                        elif ptype == "file":
                            fp = parsed["filepath"]
                            if fp:
                                task.filepath = fp
                                task.title = Path(fp).stem
                    elif line.startswith("[download] Destination:"):
                        dest_p = line.split("Destination:", 1)[1].strip()
                        if dest_p:
                            task.title = Path(dest_p).stem
                            if not task.filepath:
                                task.filepath = dest_p
                            GLib.idle_add(self._update_task_row, task)
                    elif "ERROR:" in line:
                        last_err = line.split("ERROR:", 1)[1].strip()[:220]

                rc = proc.wait()
                with self._task_lock:
                    self._procs.pop(task.task_id, None)
                    if task.status == "cancelled":
                        pass
                    elif rc == 0 or (task.filepath and Path(task.filepath).is_file()):
                        task.status = "done"
                        task.progress = 1.0
                        if task.filepath and Path(task.filepath).is_file():
                            sz_mb = Path(task.filepath).stat().st_size / (1024 * 1024)
                            task.size_text = f"{sz_mb:.1f} MB"
                        self._set_status(f"Đã tải xong: {task.title}")
                    else:
                        task.status = "failed"
                        task.error = last_err or f"Mã lỗi yt-dlp ({rc})"
                        self._set_status(f"Tải thất bại: {task.error}")
            except Exception as exc:
                with self._task_lock:
                    self._procs.pop(task.task_id, None)
                    if task.status != "cancelled":
                        task.status = "failed"
                        task.error = str(exc)

            GLib.idle_add(self._finish_task_ui, task)

    def _finish_task_ui(self, task: DownloadTask) -> bool:
        self._persist_history()
        self._rebuild_task_list()
        return False

    def _cancel_task(self, task: DownloadTask) -> None:
        with self._task_lock:
            if task.status not in ("queued", "downloading", "merging"):
                return
            task.status = "cancelled"
            proc = self._procs.pop(task.task_id, None)
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        self._persist_history()
        self._rebuild_task_list()
        self._set_status(f"Đã hủy: {task.title}")

    def _remove_task(self, task: DownloadTask) -> None:
        if task in self.tasks:
            self.tasks.remove(task)
        self._persist_history()
        self._rebuild_task_list()

    def _clear_finished(self) -> None:
        self.tasks = [t for t in self.tasks if t.status in ("queued", "downloading", "merging")]
        self._persist_history()
        self._rebuild_task_list()
        self._set_status("Đã xóa các mục hoàn tất khỏi danh sách.")

    def _format_task_meta(self, task: DownloadTask) -> str:
        if task.status == "queued":
            return f"{task.platform} · Đang chờ trong hàng đợi…"
        if task.status == "downloading":
            pct = int(round(task.progress * 100))
            bits = [f"{task.platform}", f"Đang tải {pct}%"]
            if task.speed:
                bits.append(task.speed)
            if task.size_text:
                bits.append(task.size_text)
            if task.eta:
                bits.append(f"còn {task.eta}")
            return " · ".join(bits)
        if task.status == "merging":
            return f"{task.platform} · Đang gộp hình + âm thanh (ffmpeg)…"
        if task.status == "done":
            bits = [task.platform, "Hoàn tất"]
            if task.size_text:
                bits.append(task.size_text)
            return " · ".join(bits)
        if task.status == "cancelled":
            return f"{task.platform} · Đã hủy"
        return f"{task.platform} · Lỗi: {task.error or 'Không tải được'}"

    def _update_task_row(self, task: DownloadTask) -> bool:
        w = self._row_widgets.get(task.task_id)
        if not w:
            return False
        try:
            w["title"].set_text(task.title or task.url)
            w["meta"].set_text(self._format_task_meta(task))
            if w.get("pbar") is not None:
                w["pbar"].set_fraction(max(0.0, min(1.0, task.progress)))
        except Exception:
            pass
        return False

    def _show_task_menu(self, task: DownloadTask, event: Gdk.EventButton) -> None:
        menu = Gtk.Menu()
        exists = bool(task.filepath and Path(task.filepath).exists())
        active = task.status in ("queued", "downloading", "merging")

        def add_mi(label: str, cb, sensitive: bool = True) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(sensitive)
            mi.connect("activate", lambda _m: cb())
            menu.append(mi)

        if active:
            add_mi("Hủy tải xuống", lambda: self._cancel_task(task))
        else:
            add_mi("Mở video / âm thanh", lambda: self._open_file(task), sensitive=exists)
            add_mi("Hiển thị trong thư mục", lambda: self._reveal_file(task.filepath), sensitive=bool(task.filepath))
            add_mi(
                "Tải lại liên kết này",
                lambda: self._enqueue_download(
                    task.url,
                    self.combo_quality.get_active_id() or task.quality,
                    bool(self.chk_subs.get_active()),
                    bool(self.chk_playlist.get_active()),
                    self.combo_cookies.get_active_id() or "none",
                ),
            )

        add_mi("Sao chép liên kết gốc", lambda: self._copy_text(task.url, "Đã sao chép liên kết video."))
        if task.filepath:
            add_mi("Sao chép đường dẫn tệp", lambda: self._copy_text(task.filepath, "Đã sao chép đường dẫn tệp."))

        menu.append(Gtk.SeparatorMenuItem())
        if not active:
            add_mi("Xóa khỏi danh sách", lambda: self._remove_task(task))
            if exists:
                add_mi("Xóa tệp khỏi máy tính", lambda: self._delete_file(task))

        menu.show_all()
        menu.popup_at_pointer(event)

    def _copy_text(self, text: str, msg: str) -> None:
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text(text, -1)
        self._set_status(msg)

    def _rebuild_task_list(self) -> None:
        self._row_widgets.clear()
        for ch in list(self.list_box.get_children()):
            self.list_box.remove(ch)
            ch.destroy()

        if not self.tasks:
            empty = Gtk.Label(
                label="Chưa có video nào trong danh sách.\nDán link YouTube, Facebook, TikTok, Instagram, X, Bilibili hoặc link .mp4/.m3u8 ở trên để tải ngay!"
            )
            empty.set_justify(Gtk.Justification.CENTER)
            empty.set_line_wrap(True)
            empty.get_style_context().add_class("lp-muted")
            empty.set_margin_top(48)
            self.list_box.pack_start(empty, True, True, 0)
            self.list_box.show_all()
            return

        for task in self.tasks[:50]:
            ev = Gtk.EventBox()
            ev.set_visible_window(True)
            ev.get_style_context().add_class("lp-row")

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)

            lbl_t = Gtk.Label(label=task.title or task.url, xalign=0.0)
            lbl_t.set_ellipsize(Pango.EllipsizeMode.END)
            lbl_t.get_style_context().add_class("lp-row-title")

            lbl_m = Gtk.Label(label=self._format_task_meta(task), xalign=0.0)
            lbl_m.set_ellipsize(Pango.EllipsizeMode.END)
            lbl_m.get_style_context().add_class("lp-row-meta")

            col.pack_start(lbl_t, False, False, 0)
            col.pack_start(lbl_m, False, False, 0)

            pbar = None
            active = task.status in ("queued", "downloading", "merging")
            if active:
                pbar = Gtk.ProgressBar()
                pbar.set_fraction(max(0.0, min(1.0, task.progress)))
                col.pack_start(pbar, False, False, 2)

            row.pack_start(col, True, True, 0)

            if active:
                btn_x = Gtk.Button()
                btn_x.set_image(_sym_icon("process-stop-symbolic"))
                btn_x.get_style_context().add_class("lp-btn-secondary")
                btn_x.set_tooltip_text("Hủy tải xuống")
                btn_x.connect("clicked", lambda _b, t=task: self._cancel_task(t))
                row.pack_end(btn_x, False, False, 0)
            else:
                if task.status == "done":
                    btn_dir = Gtk.Button()
                    btn_dir.set_image(_sym_icon("folder-open-symbolic"))
                    btn_dir.get_style_context().add_class("lp-btn-secondary")
                    btn_dir.set_tooltip_text("Hiển thị trong thư mục")
                    btn_dir.connect("clicked", lambda _b, t=task: self._reveal_file(t.filepath))
                    row.pack_end(btn_dir, False, False, 0)

                    btn_play = Gtk.Button()
                    btn_play.set_image(_sym_icon("media-playback-start-symbolic"))
                    btn_play.get_style_context().add_class("lp-btn-secondary")
                    btn_play.set_tooltip_text("Mở video")
                    btn_play.connect("clicked", lambda _b, t=task: self._open_file(t))
                    row.pack_end(btn_play, False, False, 0)

            ev.add(row)

            def _on_press(_w, event, t=task, act=active):
                if event.button == 3:
                    self._show_task_menu(t, event)
                    return True
                if event.button == 1 and event.type == Gdk.EventType._2BUTTON_PRESS and not act:
                    self._open_file(t)
                    return True
                return False

            ev.connect("button-press-event", _on_press)
            self.list_box.pack_start(ev, False, False, 0)
            self._row_widgets[task.task_id] = {"title": lbl_t, "meta": lbl_m, "pbar": pbar}

        self.list_box.show_all()

    def _update_ytdlp_async(self) -> None:
        self._set_status("Đang tải bản yt-dlp mới nhất…")

        def _work() -> None:
            ok, msg = ensure_ytdlp(on_progress=self._set_status, force_update=True)

            def _ui() -> bool:
                self._refresh_engine_status()
                self._set_status("Đã cập nhật lõi yt-dlp mới nhất!" if ok else msg)
                return False

            GLib.idle_add(_ui)

        threading.Thread(target=_work, daemon=True).start()

    def _check_app_updates(self) -> None:
        self._set_status("Đang kiểm tra phiên bản LinkPod mới…")

        def _work() -> None:
            try:
                info = fetch_latest_release(__version__)
            except Exception as exc:
                GLib.idle_add(self._set_status, f"Không kiểm tra được cập nhật: {exc}")
                return

            def _ui() -> bool:
                if not info.get("update_available"):
                    self._set_status(f"LinkPod v{__version__} đang là phiên bản mới nhất.")
                    return False
                latest = info["latest_version"]
                md = Gtk.MessageDialog(
                    transient_for=self,
                    flags=Gtk.DialogFlags.MODAL,
                    message_type=Gtk.MessageType.INFO,
                    buttons=Gtk.ButtonsType.YES_NO,
                    text=f"Đã có LinkPod v{latest}!",
                )
                md.format_secondary_text(info.get("notes") or "Bấm Yes để tải và cài đặt tự động 1 chạm.")
                resp = md.run()
                md.destroy()
                if resp == Gtk.ResponseType.YES:
                    asset = info.get("asset")
                    if asset and asset.get("browser_download_url"):
                        self._download_and_install_update(asset["browser_download_url"], asset["name"])
                    else:
                        subprocess.Popen(["xdg-open", info.get("html_url") or DOWNLOAD_PAGE])
                return False

            GLib.idle_add(_ui)

        threading.Thread(target=_work, daemon=True).start()

    def _download_and_install_update(self, url: str, name: str) -> None:
        self._set_status(f"Đang tải {name}…")

        def _work() -> None:
            try:
                deb = download_deb(
                    url,
                    name,
                    on_progress=lambda d, tot: self._set_status(
                        f"Đang tải {name}: {int(d * 100 / tot)}%" if tot else f"Đang tải {name}…"
                    ),
                )
                self._set_status("Đang cài đặt bản cập nhật LinkPod…")
                ok, msg = install_deb(deb)
                self._set_status(msg)
                if ok:
                    GLib.idle_add(self._prompt_restart)
            except Exception as exc:
                self._set_status(f"Lỗi cập nhật: {exc}")

        threading.Thread(target=_work, daemon=True).start()

    def _prompt_restart(self) -> bool:
        md = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Cập nhật LinkPod hoàn tất!",
        )
        md.format_secondary_text("Khởi động lại LinkPod ngay để áp dụng phiên bản mới?")
        resp = md.run()
        md.destroy()
        if resp == Gtk.ResponseType.YES:
            launcher = "/usr/bin/linkpod" if Path("/usr/bin/linkpod").is_file() else str(ROOT_DIR / "linkpod-app")
            subprocess.Popen([launcher], start_new_session=True)
            self.app_ref.quit()
        return False

    def _on_close(self, *_args) -> bool:
        if getattr(self, "_bridge", None) is not None:
            self._bridge.stop()
        for proc in list(self._procs.values()):
            try:
                proc.terminate()
            except Exception:
                pass
        self._procs.clear()
        self._persist_history()
        return False


class LinkPodApplication(Gtk.Application):
    def __init__(self, initial_urls: Optional[List[str]] = None) -> None:
        super().__init__(application_id="vn.pod.linkpod", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.initial_urls = initial_urls or []
        self._css_loaded = False

    def _load_css(self) -> None:
        if self._css_loaded:
            return
        css_file = Path(__file__).resolve().parent / "styles.css"
        if css_file.is_file():
            provider = Gtk.CssProvider()
            provider.load_from_path(str(css_file))
            screen = Gdk.Screen.get_default()
            if screen is not None:
                Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css_loaded = True

    def do_activate(self) -> None:
        self._load_css()
        win = self.get_active_window()
        if win is None:
            win = LinkPodWindow(self, initial_urls=self.initial_urls)
            win.show_all()
        else:
            win.present()


def main(argv: Optional[List[str]] = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    urls = [a for a in args if a.startswith(("http://", "https://"))]
    app = LinkPodApplication(initial_urls=urls)
    return app.run([sys.argv[0]])
