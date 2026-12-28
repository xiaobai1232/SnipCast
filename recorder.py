"""SnipCast: Windows screenshot, pinning and screen recording tools."""

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import winreg
from datetime import datetime
from tkinter import filedialog, messagebox

import imageio_ffmpeg
import pystray
from PIL import Image, ImageTk
from snip_panel import build_panel, logo

from snip_tool import PinnedWindow, SnipOverlay
from win_utils import (
    GlobalHotkeyManager,
    enable_dpi_awareness,
    get_virtual_screen_bounds,
    grab_clipboard_content,
)


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, kind = winreg.QueryValueEx(key, "SnipCast")
            return kind == winreg.REG_SZ and bool(value)
    except FileNotFoundError:
        return False


def set_startup(enabled):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if getattr(sys, "frozen", False):
                command = [sys.executable]
            else:
                pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                command = [pythonw, os.path.abspath(__file__)]
            winreg.SetValueEx(key, "SnipCast", 0, winreg.REG_SZ, subprocess.list2cmdline(command))
        else:
            try:
                winreg.DeleteValue(key, "SnipCast")
            except FileNotFoundError:
                pass


def default_output_dir() -> str:
    videos = os.path.join(os.path.expanduser("~"), "Videos", "ScreenRecordings")
    os.makedirs(videos, exist_ok=True)
    return videos


class RecordRegionOverlay(tk.Toplevel):
    """Fullscreen translucent overlay for dragging a screen recording region."""

    def __init__(self, master: tk.Tk, on_selected, on_cancel):
        super().__init__(master)
        self.on_selected = on_selected
        self.on_cancel = on_cancel

        vx, vy, vw, vh = get_virtual_screen_bounds()
        self.vx, self.vy, self.vw, self.vh = vx, vy, vw, vh

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.34)
        self.configure(bg="#050811", cursor="crosshair")
        self.geometry(f"{vw}x{vh}+{vx}+{vy}")

        self.canvas = tk.Canvas(
            self, width=vw, height=vh, bg="#050811", highlightthickness=0, cursor="crosshair"
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.canvas.create_text(
            vw // 2,
            48,
            text="按住鼠标左键拖拽框选录屏区域   |   按 Esc 取消",
            fill="#e2e8f0",
            font=("Microsoft YaHei UI", 14, "bold"),
        )

        self.start_x = 0
        self.start_y = 0
        self.rect_id = None
        self.label_bg_id = None
        self.label_id = None
        self.dragging = False

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._cancel)
        self.bind("<Button-3>", self._cancel)
        self.focus_force()

    def _on_press(self, event) -> None:
        self.dragging = True
        self.start_x = event.x
        self.start_y = event.y
        for item in (self.rect_id, self.label_bg_id, self.label_id):
            if item:
                self.canvas.delete(item)

        self.rect_id = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="#00e5ff", width=2, fill="#0f293a"
        )
        self.label_bg_id = self.canvas.create_rectangle(0, 0, 0, 0, fill="#090d16", outline="#00e5ff")
        self.label_id = self.canvas.create_text(
            self.start_x, self.start_y, text="", fill="#00e5ff",
            font=("Consolas", 11, "bold"), anchor="nw"
        )

    def _on_drag(self, event) -> None:
        if not self.dragging:
            return
        x1, y1 = min(self.start_x, event.x), min(self.start_y, event.y)
        x2, y2 = max(self.start_x, event.x), max(self.start_y, event.y)
        self.canvas.coords(self.rect_id, x1, y1, x2, y2)

        w, h = max(1, x2 - x1), max(1, y2 - y1)
        lx = x1
        ly = y1 - 28 if y1 > 34 else y2 + 8
        self.canvas.itemconfigure(self.label_id, text=f" {w} × {h} px ")
        self.canvas.coords(self.label_id, lx + 4, ly + 3)
        bbox = self.canvas.bbox(self.label_id)
        if bbox:
            self.canvas.coords(self.label_bg_id, bbox[0] - 4, bbox[1] - 2, bbox[2] + 4, bbox[3] + 2)

    def _on_release(self, event) -> None:
        if not self.dragging:
            return
        self.dragging = False
        x1, y1 = min(self.start_x, event.x), min(self.start_y, event.y)
        x2, y2 = max(self.start_x, event.x), max(self.start_y, event.y)
        w, h = x2 - x1, y2 - y1
        self.destroy()
        if w < 16 or h < 16:
            self.on_cancel("选区过小（需大于 16×16 像素），已取消。")
            return
        self.on_selected(self.vx + x1, self.vy + y1, w, h)

    def _cancel(self, _event=None) -> None:
        self.destroy()
        self.on_cancel(None)


class RegionBorder(tk.Toplevel):
    """Click-through glowing border drawn outside the capture region."""

    TRANS_COLOR = "#010203"

    def __init__(self, master: tk.Tk, x: int, y: int, w: int, h: int):
        super().__init__(master)
        pad = 3
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-transparentcolor", self.TRANS_COLOR)
        self.configure(bg=self.TRANS_COLOR)
        self.geometry(f"{w + pad * 2}x{h + pad * 2}+{x - pad}+{y - pad}")

        canvas = tk.Canvas(
            self, width=w + pad * 2, height=h + pad * 2,
            bg=self.TRANS_COLOR, highlightthickness=0
        )
        canvas.pack(fill=tk.BOTH, expand=True)
        canvas.create_rectangle(
            1, 1, w + pad * 2 - 2, h + pad * 2 - 2,
            outline="#ff3b5c", width=2, dash=(8, 4)
        )


class RecordingBar(tk.Toplevel):
    """Compact floating toolbar shown while recording is active."""

    def __init__(self, master: tk.Tk, x: int, y: int, w: int, h: int, fps: int, fmt: str, on_stop, on_cancel):
        super().__init__(master)
        self.on_stop = on_stop
        self.on_cancel = on_cancel
        self.start_ts = time.monotonic()

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#111827", highlightbackground="#38bdf8", highlightthickness=1)

        bar_w, bar_h = 335, 42
        vx, vy, vw, vh = get_virtual_screen_bounds()
        pos_x = max(vx + 8, min(x, vx + vw - bar_w - 8))
        pos_y = y - bar_h - 10 if (y - bar_h - 10) >= vy else min(y + h + 10, vy + vh - bar_h - 8)
        self.geometry(f"{bar_w}x{bar_h}+{pos_x}+{pos_y}")

        self.dot_label = tk.Label(self, text="●", fg="#ff3b5c", bg="#111827", font=("Segoe UI", 12))
        self.dot_label.pack(side=tk.LEFT, padx=(10, 4))

        self.timer_label = tk.Label(
            self, text="00:00", fg="#f8fafc", bg="#111827", font=("Consolas", 11, "bold")
        )
        self.timer_label.pack(side=tk.LEFT, padx=(0, 8))

        tk.Label(
            self, text=f"{w}×{h} · {fps}fps · {fmt.upper()}",
            fg="#94a3b8", bg="#111827", font=("Consolas", 9)
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            self, text="取消", command=self.on_cancel,
            bg="#1f2937", fg="#cbd5e1", activebackground="#374151", activeforeground="#ffffff",
            relief=tk.FLAT, font=("Microsoft YaHei UI", 9), padx=8, pady=2, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(4, 8))

        tk.Button(
            self, text="■ 停止", command=self.on_stop,
            bg="#ef4444", fg="#ffffff", activebackground="#dc2626", activeforeground="#ffffff",
            relief=tk.FLAT, font=("Microsoft YaHei UI", 9, "bold"), padx=10, pady=2, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=2)

        self._blink_on = True
        self._tick()

    def _tick(self) -> None:
        if not self.winfo_exists():
            return
        elapsed = int(time.monotonic() - self.start_ts)
        mins, secs = divmod(elapsed, 60)
        self.timer_label.configure(text=f"{mins:02d}:{secs:02d}")
        self._blink_on = not self._blink_on
        self.dot_label.configure(fg="#ff3b5c" if self._blink_on else "#4b1d28")
        self.after(500, self._tick)


class SnipCastApp:
    """Main controller for SnipCast."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("SnipCast")
        self.root.resizable(False, False)
        self.root.configure(bg="#f4f6fa")

        self.ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        self.output_dir = tk.StringVar(value=default_output_dir())
        self.fps_var = tk.IntVar(value=30)
        self.fmt_var = tk.StringVar(value="mp4")
        self.cursor_var = tk.BooleanVar(value=True)
        self.border_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="就绪 · 可使用全局快捷键")
        self.last_file: str | None = None

        self.proc: subprocess.Popen | None = None
        self.border_win: RegionBorder | None = None
        self.bar_win: RecordingBar | None = None
        self.temp_video_path: str | None = None
        self.final_output_path: str | None = None
        self.is_recording = False
        self.is_snipping = False
        self._restore_main_after_record = False
        self.tray_icon: pystray.Icon | None = None

        self.startup_var = tk.BooleanVar(value=False)
        self._refresh_startup()
        self.open_file_btn = None
        self.root.iconphoto(True, *(ImageTk.PhotoImage(logo().resize((n,n), Image.Resampling.LANCZOS))
                                    for n in (16, 24, 32, 48, 64)))
        self._start_tray_icon()
        self.hotkeys = GlobalHotkeyManager(
            self.root,
            {
                1: lambda: self.start_snip(from_hotkey=True),
                2: self.paste_from_clipboard,
                3: self.toggle_record_hotkey,
                4: lambda: self.start_snip(from_hotkey=True, scroll_only=True),
            },
        )
        # Clicking window X hides to system tray (true background mode)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

    def _start_tray_icon(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("打开主面板", lambda _i, _m: self.root.after(0, self.show_main_window), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("区域截图 (F1)", lambda _i, _m: self.root.after(0, lambda: self.start_snip(from_hotkey=True))),
            pystray.MenuItem("滚动截图 (Shift+F1)", lambda _i, _m: self.root.after(0, lambda: self.start_snip(scroll_only=True))),
            pystray.MenuItem("剪贴板贴图 (F3)", lambda _i, _m: self.root.after(0, self.paste_from_clipboard)),
            pystray.MenuItem("框选录屏 (F9)", lambda _i, _m: self.root.after(0, lambda: self.start_region_select(from_hotkey=True))),
            pystray.MenuItem("打开保存目录", lambda _i, _m: self.root.after(0, self.open_output_dir)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("开机自启", lambda _i, _m: self.root.after(0, self.toggle_startup),
                             checked=lambda _item: self.startup_checked),
            pystray.MenuItem("完全退出", lambda _i, _m: self.root.after(0, self._quit_app)),
        )
        self.tray_icon = pystray.Icon("SnipCast", logo().resize((64, 64), Image.Resampling.LANCZOS), "SnipCast · F1 截图 / Shift+F1 滚动截图 / F3 贴图 / F9 录屏", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _refresh_startup(self):
        try:
            self.startup_checked = startup_enabled()
        except OSError:
            self.startup_checked = False
            self.status_var.set("无法读取开机自启设置")
        self.startup_var.set(self.startup_checked)
        if self.tray_icon:
            self.tray_icon.update_menu()

    def toggle_startup(self):
        try:
            set_startup(not startup_enabled())
        except OSError as exc:
            messagebox.showerror("开机自启", f"更新开机自启设置失败：{exc}", parent=self.root)
        self._refresh_startup()

    def hide_to_tray(self) -> None:
        self.root.withdraw()

    def show_main_window(self) -> None:
        self._refresh_startup()
        if self.open_file_btn is None:
            build_panel(self)
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def choose_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.output_dir.get())
        if chosen:
            self.output_dir.set(chosen)

    def open_output_dir(self) -> None:
        path = self.output_dir.get()
        os.makedirs(path, exist_ok=True)
        os.startfile(path)

    def open_last_file(self) -> None:
        if self.last_file and os.path.exists(self.last_file):
            os.startfile(self.last_file)

    # --- Screenshot and pinning ---

    def start_snip(self, from_hotkey: bool = False, scroll_only: bool = False) -> None:
        if self.is_recording or self.is_snipping:
            return
        self.is_snipping = True
        restore_main = (not from_hotkey) and (self.root.state() != "withdrawn")
        if restore_main:
            self.root.withdraw()

        def done(msg: str) -> None:
            self.is_snipping = False
            if restore_main:
                self.root.deiconify()
            self.status_var.set(msg)

        delay = 40 if from_hotkey else 160
        self.root.after(delay, lambda: SnipOverlay(self.root, self.output_dir.get(), done, scroll_only))

    def paste_from_clipboard(self) -> None:
        kind, payload = grab_clipboard_content(self.root)
        if kind == "image" and payload is not None:
            PinnedWindow(self.root, payload, is_text=False)
            self.status_var.set("已将剪贴板图片贴图到屏幕（滚轮缩放 · 双击关闭）。")
        elif kind == "text" and payload is not None:
            PinnedWindow(self.root, payload, is_text=True)
            self.status_var.set("已将剪贴板文本贴图到屏幕（左键拖拽 · 双击关闭）。")
        else:
            self.status_var.set("剪贴板中没有可贴图的图片或文本。")

    # --- Recording Features ---

    def toggle_record_hotkey(self) -> None:
        if self.is_recording:
            self.stop_recording()
        else:
            self.start_region_select(from_hotkey=True)

    def start_region_select(self, from_hotkey: bool = False) -> None:
        if self.is_recording or self.is_snipping:
            return
        self._restore_main_after_record = (not from_hotkey) and (self.root.state() != "withdrawn")
        if self._restore_main_after_record:
            self.root.withdraw()
        delay = 40 if from_hotkey else 160
        self.root.after(delay, lambda: RecordRegionOverlay(self.root, self._begin_recording, self._on_select_cancel))

    def start_fullscreen(self) -> None:
        if self.is_recording or self.is_snipping:
            return
        self._restore_main_after_record = self.root.state() != "withdrawn"
        vx, vy, vw, vh = get_virtual_screen_bounds()
        if self._restore_main_after_record:
            self.root.withdraw()
        self.root.after(160, lambda: self._begin_recording(vx, vy, vw, vh))

    def _on_select_cancel(self, reason: str | None) -> None:
        if self._restore_main_after_record:
            self.root.deiconify()
        self.status_var.set(reason if reason else "已取消框选。")

    def _begin_recording(self, x: int, y: int, w: int, h: int) -> None:
        w = max(16, w - (w % 2))
        h = max(16, h - (h % 2))
        fps = self.fps_var.get()
        fmt = self.fmt_var.get()
        draw_mouse = 1 if self.cursor_var.get() else 0

        os.makedirs(self.output_dir.get(), exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.final_output_path = os.path.join(self.output_dir.get(), f"REC_{stamp}.{fmt}")
        self.temp_video_path = (
            os.path.join(self.output_dir.get(), f".tmp_{stamp}.mp4")
            if fmt == "gif"
            else self.final_output_path
        )

        # NOTE: stderr MUST be DEVNULL (never un-drained PIPE) so ffmpeg never deadlocks on 'q'.
        # Use -profile:v main + -movflags +faststart for legacy Windows Media Player compatibility.
        cmd = [
            self.ffmpeg_exe,
            "-y",
            "-nostats",
            "-loglevel", "error",
            "-f", "gdigrab",
            "-framerate", str(fps),
            "-draw_mouse", str(draw_mouse),
            "-offset_x", str(x),
            "-offset_y", str(y),
            "-video_size", f"{w}x{h}",
            "-i", "desktop",
            "-c:v", "libx264",
            "-profile:v", "main",
            "-level", "4.0",
            "-preset", "ultrafast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            self.temp_video_path,
        ]

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
        self.is_recording = True

        if self.border_var.get():
            self.border_win = RegionBorder(self.root, x, y, w, h)
        self.bar_win = RecordingBar(
            self.root, x, y, w, h, fps, fmt,
            on_stop=self.stop_recording,
            on_cancel=self.cancel_recording,
        )

    def _cleanup_overlays(self) -> None:
        if self.bar_win and self.bar_win.winfo_exists():
            self.bar_win.destroy()
        self.bar_win = None
        if self.border_win and self.border_win.winfo_exists():
            self.border_win.destroy()
        self.border_win = None

    def stop_recording(self) -> None:
        if not self.is_recording or not self.proc:
            return
        self.is_recording = False
        self._cleanup_overlays()
        if self._restore_main_after_record:
            self.root.deiconify()
        self.status_var.set("正在封装保存视频，请稍候...")

        proc = self.proc
        self.proc = None
        tmp_path = self.temp_video_path
        out_path = self.final_output_path
        fmt = self.fmt_var.get()

        def finalize() -> None:
            try:
                if proc.stdin:
                    proc.stdin.write(b"q\n")
                    proc.stdin.flush()
                proc.wait(timeout=15)
            except Exception:
                proc.terminate()
                proc.wait(timeout=5)

            if fmt == "gif" and tmp_path and os.path.exists(tmp_path):
                creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                gif_cmd = [
                    self.ffmpeg_exe, "-y", "-i", tmp_path,
                    "-vf", "fps=15,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse",
                    out_path,
                ]
                subprocess.run(
                    gif_cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creation_flags,
                    check=False,
                )
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

            self.root.after(0, lambda: self._on_saved(out_path))

        threading.Thread(target=finalize, daemon=True).start()

    def _on_saved(self, out_path: str | None) -> None:
        if out_path and os.path.exists(out_path):
            size_mb = os.path.getsize(out_path) / (1024 * 1024)
            self.last_file = out_path
            if self.open_file_btn is not None:
                self.open_file_btn.configure(state=tk.NORMAL, cursor="hand2")
            self.status_var.set(f"录制完成！已保存至：\n{os.path.basename(out_path)} ({size_mb:.2f} MB)")
        else:
            self.status_var.set("录制保存失败，请检查权限或重试。")

    def cancel_recording(self) -> None:
        if not self.is_recording or not self.proc:
            return
        self.is_recording = False
        self._cleanup_overlays()
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()
        self.proc = None
        for p in (self.temp_video_path, self.final_output_path):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        if self._restore_main_after_record:
            self.root.deiconify()
        self.status_var.set("已取消本次录制，未保存文件。")

    def _quit_app(self) -> None:
        if self.is_recording:
            if not messagebox.askyesno("确认退出", "当前正在录制中，退出将取消录制，确定吗？"):
                return
            self.cancel_recording()
        self.hotkeys.stop()
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    enable_dpi_awareness()
    SnipCastApp().run()
