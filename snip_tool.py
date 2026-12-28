"""SnipCast screenshot overlay: auto window detection, smooth mask, annotations, and in-place pinning."""

import math
import os
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox

from scroll_capture import MAX_PIXELS, ScrollCapture

import snip_toolbar as bar

from PIL import Image, ImageDraw, ImageFont, ImageGrab, ImageTk

from win_utils import (
    copy_image_to_clipboard,
    copy_text_to_clipboard,
    enum_visible_windows,
    get_virtual_screen_bounds,
)


class PinnedWindow(tk.Toplevel):
    """Always-on-top borderless floating window for pinned screenshots or text."""

    def __init__(
        self,
        master: tk.Tk,
        content: Image.Image | str,
        is_text: bool = False,
        pos_x: int = 120,
        pos_y: int = 120,
    ):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.alpha_val = 1.0
        self.is_text = is_text

        self._drag_x = 0
        self._drag_y = 0

        if is_text:
            self.orig_img = None
            self.configure(bg="#111827", highlightbackground="#00e5ff", highlightthickness=1)
            lbl = tk.Label(
                self,
                text=str(content),
                fg="#f8fafc",
                bg="#111827",
                font=("Microsoft YaHei UI", 11),
                justify="left",
                padx=14,
                pady=10,
                wraplength=460,
            )
            lbl.pack()
            self.widget = lbl
            self.geometry(f"+{pos_x}+{pos_y}")
        else:
            assert isinstance(content, Image.Image)
            self.orig_img = content.convert("RGBA")
            self.scale = 1.0
            self.configure(bg="#000000", highlightbackground="#00e5ff", highlightthickness=1)
            self.photo = ImageTk.PhotoImage(self.orig_img)
            lbl = tk.Label(self, image=self.photo, bd=0, bg="#000000")
            lbl.pack()
            self.widget = lbl
            self.geometry(f"{self.orig_img.width}x{self.orig_img.height}+{pos_x}+{pos_y}")
            self.widget.bind("<MouseWheel>", self._on_wheel)

        self.widget.bind("<ButtonPress-1>", self._start_drag)
        self.widget.bind("<B1-Motion>", self._on_drag)
        self.widget.bind("<Double-Button-1>", lambda _e: self.destroy())
        self.widget.bind("<Button-3>", self._show_menu)
        self.bind("<Escape>", lambda _e: self.destroy())

        self.menu = tk.Menu(self, tearoff=0, bg="#1e293b", fg="#f8fafc")
        if not is_text:
            self.menu.add_command(label="复制图片 (Ctrl+C)", command=self._copy_img)
            self.menu.add_command(label="保存图片...", command=self._save_img)
            self.menu.add_command(label="重置 100% 缩放", command=lambda: self._set_scale(1.0))
            self.menu.add_separator()
        else:
            self.menu.add_command(
                label="复制文本", command=lambda: copy_text_to_clipboard(self.master, str(content))
            )
            self.menu.add_separator()
        self.menu.add_command(label="透明度 100%", command=lambda: self._set_alpha(1.0))
        self.menu.add_command(label="透明度 75%", command=lambda: self._set_alpha(0.75))
        self.menu.add_command(label="透明度 45%", command=lambda: self._set_alpha(0.45))
        self.menu.add_separator()
        self.menu.add_command(label="关闭贴图 (双击 / Esc)", command=self.destroy)

    def destroy(self):
        super().destroy()
        self.photo = self.orig_img = None
        self.widget = self.menu = None

    def _start_drag(self, event) -> None:
        self._drag_x = event.x_root - self.winfo_x()
        self._drag_y = event.y_root - self.winfo_y()

    def _on_drag(self, event) -> None:
        nx = event.x_root - self._drag_x
        ny = event.y_root - self._drag_y
        self.geometry(f"+{nx}+{ny}")

    def _on_wheel(self, event) -> None:
        if not self.orig_img:
            return
        factor = 1.1 if event.delta > 0 else 0.9
        self._set_scale(max(0.2, min(4.0, self.scale * factor)))

    def _set_scale(self, new_scale: float) -> None:
        if not self.orig_img:
            return
        self.scale = new_scale
        nw = max(24, int(self.orig_img.width * self.scale))
        nh = max(24, int(self.orig_img.height * self.scale))
        resized = self.orig_img.resize((nw, nh), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(resized)
        self.widget.configure(image=self.photo)
        self.geometry(f"{nw}x{nh}")

    def _set_alpha(self, val: float) -> None:
        self.alpha_val = val
        self.attributes("-alpha", val)

    def _copy_img(self) -> None:
        if self.orig_img:
            copy_image_to_clipboard(self.orig_img)

    def _save_img(self) -> None:
        if not self.orig_img:
            return
        p = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg")],
            initialfile=f"PIN_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png",
        )
        if p:
            self.orig_img.save(p)

    def _show_menu(self, event) -> None:
        self.menu.tk_popup(event.x_root, event.y_root)


class SnipOverlay(tk.Toplevel):
    """SnipCast frozen-screen capture with auto window detection, smooth mask, and floating toolbar."""

    BLOCK = 12

    def __init__(self, master: tk.Tk, default_save_dir: str, on_done, scroll_only=False):
        super().__init__(master)
        self.withdraw()
        self.attributes("-alpha", 0.0)
        self.default_save_dir = default_save_dir
        self.on_done = on_done
        self.scroll_only = scroll_only

        vx, vy, vw, vh = get_virtual_screen_bounds()
        self.vx, self.vy, self.vw, self.vh = vx, vy, vw, vh

        # Only allow auto-highlighting completely unoccluded windows (in Z-order);
        # partially covered windows (like Explorer peeking behind Antigravity) must never be auto-boxed.
        raw_rects = [
            (
                max(0, l - vx),
                max(0, t - vy),
                min(vw, r - vx),
                min(vh, b - vy),
            )
            for (l, t, r, b) in enum_visible_windows()
        ]
        self.window_rects: list[tuple[int, int, int, int]] = []
        front_rects: list[tuple[int, int, int, int]] = []
        for r in raw_rects:
            if (r[2] - r[0]) < 24 or (r[3] - r[1]) < 24:
                continue
            occluded = any(
                not (r[2] <= f[0] or r[0] >= f[2] or r[3] <= f[1] or r[1] >= f[3])
                for f in front_rects
            )
            if not occluded:
                self.window_rects.append(r)
            front_rects.append(r)

        # Freeze full virtual screen once
        self.full_img = ImageGrab.grab(all_screens=True)
        if self.full_img.mode != "RGB":
            self.full_img = self.full_img.convert("RGB")
        self.tk_full = ImageTk.PhotoImage(self.full_img)

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{vw}x{vh}+{vx}+{vy}")

        self.canvas = tk.Canvas(self, width=vw, height=vh, highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill=tk.BOTH, expand=True)
        dim = Image.blend(self.full_img, Image.new("RGB", (vw, vh), "#101828"), 0.46)
        self.dim = ImageTk.PhotoImage(dim)
        del dim
        self.screen = tk.PhotoImage(width=vw, height=vh)
        # Start at desktop brightness. Hover only outlines a window.
        self.screen.tk.call(str(self.screen), "copy", str(self.tk_full))
        self.canvas.create_image(0, 0, image=self.screen, anchor="nw")
        self.visible_box = (0, 0, vw, vh)
        self.border_item = self.canvas.create_rectangle(0, 0, 0, 0, outline=bar.BLUE, state=tk.HIDDEN)
        self.handles = [self.canvas.create_oval(0, 0, 0, 0, fill="white", outline=bar.BLUE,
                                              width=2, state=tk.HIDDEN) for _ in range(8)]
        self.info_bg = self.canvas.create_image(0, 0, anchor="nw", state=tk.HIDDEN)

        # Pre-create loupe canvas items (debounced so fast mouse movement has 0 micro-stutters)
        self.tk_loupe = None
        self._loupe_after_id = None
        self._loupe_visible = False
        self.loupe_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#0b0f19", outline="#334155", width=1, state=tk.HIDDEN)
        self.loupe_img = self.canvas.create_image(0, 0, anchor="nw", state=tk.HIDDEN)
        self.loupe_ch_h = self.canvas.create_line(0, 0, 0, 0, fill=bar.BLUE, width=1, state=tk.HIDDEN)
        self.loupe_ch_v = self.canvas.create_line(0, 0, 0, 0, fill=bar.BLUE, width=1, state=tk.HIDDEN)
        self.loupe_sw = self.canvas.create_rectangle(0, 0, 0, 0, fill="#000000", outline="#ffffff", state=tk.HIDDEN)
        self.loupe_txt = self.canvas.create_text(0, 0, text="", fill="#e2e8f0", font=("Consolas", 8), anchor="w", state=tk.HIDDEN)
        self._last_hex = "#000000"

        self.phase = "select"  # 'select' | 'edit'
        self.start_x = 0
        self.start_y = 0
        self.sel_box: tuple[int, int, int, int] | None = None
        self.hover_win_box: tuple[int, int, int, int] | None = None
        self.dragging = False
        self.drag_moved = False

        # Annotation & resize state
        self.tool = "move"  # move | rect | oval | arrow | pen | highlight | mosaic | text
        self.draw_color = next(iter(bar.COLORS))
        self.annotations: list[dict] = []
        self.cur_draw: dict | None = None
        self.cur_canvas_item: int | None = None
        self.resize_mode: str | None = None
        self.resize_orig_box: tuple[int, int, int, int] | None = None
        self.resize_start = (0, 0)

        self.toolbar_pos = None
        self.toolbar_hover = None
        self.toolbar_id = self.canvas.create_image(0, 0, anchor="nw")
        self.tip_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#202b40", outline="", state=tk.HIDDEN)
        self.tip = self.canvas.create_text(0, 0, font=("Microsoft YaHei UI", -13), fill="white", state=tk.HIDDEN)
        self.editor = None
        self.text_font = ImageFont.truetype("msyhbd.ttc", 18)
        self.badge_font = ImageFont.truetype("msyh.ttc", 13)

        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<Escape>", self._escape)
        self.canvas.bind("<Button-3>", self._escape)
        self.bind("c", self._copy_hovered_color)
        self.bind("C", self._copy_hovered_color)
        self.canvas.bind("<Control-c>", lambda _e: self._action_copy())
        self.bind("<Control-s>", lambda _e: self._action_save())
        self.canvas.bind("<Control-z>", lambda _e: self._undo())
        self.bind("<F3>", lambda _e: self._action_pin())
        # Map invisibly until Tk has painted the complete first frame.
        self.update_idletasks()
        self.deiconify()
        self.update_idletasks()
        mx, my = self.winfo_pointerxy()
        self.hover_win_box = self._find_window_at(mx - vx, my - vy)
        if self.hover_win_box:
            self._update_box_fast(*self.hover_win_box)
        self.update_idletasks()
        self.attributes("-alpha", 1.0)
        self.canvas.focus_force()

    def _find_window_at(self, mx: int, my: int) -> tuple[int, int, int, int] | None:
        for l, t, r, b in self.window_rects:
            if l <= mx <= r and t <= my <= b:
                return (l, t, r, b)
        return None

    def _set_loupe_visible(self, visible: bool) -> None:
        if self._loupe_visible == visible:
            return
        self._loupe_visible = visible
        st = tk.NORMAL if visible else tk.HIDDEN
        for item in (self.loupe_bg, self.loupe_img, self.loupe_ch_h, self.loupe_ch_v, self.loupe_sw, self.loupe_txt):
            self.canvas.itemconfigure(item, state=st)

    def _cancel_loupe_timer(self) -> None:
        if self._loupe_after_id is not None:
            try:
                self.after_cancel(self._loupe_after_id)
            except Exception:
                pass
            self._loupe_after_id = None

    def _schedule_loupe(self, mx: int, my: int) -> None:
        self._cancel_loupe_timer()
        # Hide heavy bitmap loupe while moving fast so cursor stays 100% native smooth;
        # show magnifier + color picker automatically as soon as cursor pauses (~65ms).
        self._set_loupe_visible(False)
        self._loupe_after_id = self.after(65, lambda: self._update_loupe(mx, my))

    def _update_loupe(self, mx: int, my: int) -> None:
        self._loupe_after_id = None
        if self.phase != "select" or self.dragging:
            return
        px = max(0, min(self.full_img.width - 1, mx))
        py = max(0, min(self.full_img.height - 1, my))
        r, g, b = self.full_img.getpixel((px, py))
        hex_c = f"#{r:02X}{g:02X}{b:02X}"
        self._last_hex = hex_c

        half = 7
        patch = self.full_img.crop((
            max(0, px - half), max(0, py - half),
            min(self.full_img.width, px + half + 1), min(self.full_img.height, py + half + 1)
        )).resize((96, 96), Image.Resampling.NEAREST)
        new_loupe = ImageTk.PhotoImage(patch)
        self.canvas.itemconfigure(self.loupe_img, image=new_loupe)
        self.tk_loupe = new_loupe

        lx = mx + 18 if mx + 135 < self.vw else mx - 122
        ly = my + 18 if my + 145 < self.vh else my - 135

        self._set_loupe_visible(True)
        self.canvas.coords(self.loupe_bg, lx, ly, lx + 104, ly + 130)
        self.canvas.coords(self.loupe_img, lx + 4, ly + 4)
        self.canvas.coords(self.loupe_ch_h, lx + 4, ly + 52, lx + 100, ly + 52)
        self.canvas.coords(self.loupe_ch_v, lx + 52, ly + 4, lx + 52, ly + 100)
        self.canvas.coords(self.loupe_sw, lx + 6, ly + 106, lx + 20, ly + 122)
        self.canvas.itemconfigure(self.loupe_sw, fill=hex_c)
        self.canvas.coords(self.loupe_txt, lx + 26, ly + 114)
        self.canvas.itemconfigure(self.loupe_txt, text=f"{hex_c}\n按C复制")

    def _copy_hovered_color(self, _event=None) -> None:
        if self.phase == "select":
            copy_text_to_clipboard(self.master, self._last_hex)
            self._close(f"已复制颜色代码：{self._last_hex}")

    def _hit_test_resize(self, mx: int, my: int) -> str | None:
        if not self.sel_box:
            return None
        x1, y1, x2, y2 = self.sel_box
        m = 8
        on_l = abs(mx - x1) <= m and y1 - m <= my <= y2 + m
        on_r = abs(mx - x2) <= m and y1 - m <= my <= y2 + m
        on_t = abs(my - y1) <= m and x1 - m <= mx <= x2 + m
        on_b = abs(my - y2) <= m and x1 - m <= mx <= x2 + m
        if on_t and on_l: return "tl"
        if on_t and on_r: return "tr"
        if on_b and on_l: return "bl"
        if on_b and on_r: return "br"
        if on_l: return "l"
        if on_r: return "r"
        if on_t: return "t"
        if on_b: return "b"
        if x1 < mx < x2 and y1 < my < y2 and self.tool == "move":
            return "move"
        return None

    def _on_motion(self, event) -> None:
        if self.phase == "select" and not self.dragging:
            win_box = self._find_window_at(event.x, event.y)
            if win_box != self.hover_win_box:
                self.hover_win_box = win_box
                if win_box:
                    self._update_box_fast(*win_box)
                else:
                    self.canvas.itemconfigure(self.border_item, state=tk.HIDDEN)
                    self.canvas.itemconfigure(self.info_bg, state=tk.HIDDEN)
            self._schedule_loupe(event.x, event.y)
            return

        key = self._toolbar_at(event.x, event.y)
        if key != self.toolbar_hover:
            self.toolbar_hover = key
            self._paint_toolbar()
        if key:
            self.canvas.configure(cursor="hand2" if key in bar.LABELS else "arrow")
            return
        if self.tool != "move":
            self.canvas.configure(cursor="xterm" if self.tool == "text" else "tcross")
        if self.phase == "edit" and self.tool == "move":
            hit = self._hit_test_resize(event.x, event.y)
            cursors = {
                "tl": "size_nw_se", "br": "size_nw_se",
                "tr": "size_ne_sw", "bl": "size_ne_sw",
                "l": "size_we", "r": "size_we",
                "t": "size_ns", "b": "size_ns",
                "move": "fleur",
            }
            self.canvas.configure(cursor=cursors.get(hit, "arrow"))

    def _on_press(self, event) -> None:
        if self.phase == "select":
            self._cancel_loupe_timer()
            self._set_loupe_visible(False)
            self.dragging = True
            self.drag_moved = False
            self.start_x = event.x
            self.start_y = event.y
            return

        if self.phase == "edit" and self.sel_box:
            key = self._toolbar_at(event.x, event.y)
            if key in bar.COLORS:
                self.draw_color = key
                if self.editor:
                    self._queue_editor_paint()
                    self.editor.focus_set()
                self._paint_toolbar()
                return
            if self.editor and not key:
                x, y = self.text_pos
                w, h = self.editor_size
                if x <= event.x < x+w and y <= event.y < y+h:
                    self._editor_mouse(event, "<ButtonPress-1>")
                    return
            self._finish_text()
            if key:
                self._activate(key)
                return
            if self.tool == "move":
                hit = self._hit_test_resize(event.x, event.y)
                if hit:
                    self.resize_mode = hit
                    self.resize_orig_box = self.sel_box
                    self.resize_start = (event.x, event.y)
                return

            x1, y1, x2, y2 = self.sel_box
            if not (x1 <= event.x <= x2 and y1 <= event.y <= y2):
                return
            if self.tool == "text":
                self._start_text(event.x, event.y)
                return

            self.cur_draw = {
                "type": self.tool,
                "x1": event.x, "y1": event.y, "x2": event.x, "y2": event.y,
                "pts": [(event.x, event.y)],
                "color": self.draw_color,
                "cids": [],
            }
            if self.tool == "rect":
                self.cur_canvas_item = self.canvas.create_rectangle(
                    event.x, event.y, event.x, event.y, outline=self.draw_color, width=3
                )
            elif self.tool == "oval":
                self.cur_canvas_item = self.canvas.create_oval(
                    event.x, event.y, event.x, event.y, outline=self.draw_color, width=3
                )
            elif self.tool == "arrow":
                self.cur_canvas_item = self.canvas.create_line(
                    event.x, event.y, event.x, event.y, fill=self.draw_color, width=3, arrow=tk.LAST, arrowshape=(14, 16, 6)
                )
            elif self.tool in ("highlight", "mosaic"):
                self._begin_brush()
                self._brush(event.x, event.y)

    def _on_drag(self, event) -> None:
        if self.editor and self.editor_drag:
            self._editor_mouse(event, "<B1-Motion>")
            return
        if self.phase == "select" and self.dragging:
            if abs(event.x - self.start_x) > 4 or abs(event.y - self.start_y) > 4:
                if not self.drag_moved:
                    self.drag_moved = True
                    self._set_loupe_visible(False)  # hide loupe during drag for 0.5ms/frame smoothness
            if self.drag_moved:
                x1 = max(0, min(self.start_x, event.x))
                y1 = max(0, min(self.start_y, event.y))
                x2 = min(self.vw, max(self.start_x, event.x))
                y2 = min(self.vh, max(self.start_y, event.y))
                self._update_box_fast(x1, y1, x2, y2)
            return

        if self.phase == "edit" and self.tool == "move" and self.resize_mode and self.resize_orig_box:
            self._show_handles(False)
            ox1, oy1, ox2, oy2 = self.resize_orig_box
            dx = event.x - self.resize_start[0]
            dy = event.y - self.resize_start[1]
            nx1, ny1, nx2, ny2 = ox1, oy1, ox2, oy2
            m = self.resize_mode
            if m == "move":
                w, h = ox2 - ox1, oy2 - oy1
                nx1 = max(0, min(self.vw - w, ox1 + dx))
                ny1 = max(0, min(self.vh - h, oy1 + dy))
                nx2, ny2 = nx1 + w, ny1 + h
            else:
                if "l" in m: nx1 = max(0, min(ox2 - 16, ox1 + dx))
                if "r" in m: nx2 = min(self.vw, max(ox1 + 16, ox2 + dx))
                if "t" in m: ny1 = max(0, min(oy2 - 16, oy1 + dy))
                if "b" in m: ny2 = min(self.vh, max(oy1 + 16, oy2 + dy))
            self.sel_box = (nx1, ny1, nx2, ny2)
            self._update_box_fast(nx1, ny1, nx2, ny2)
            self._position_toolbar(nx1, ny1, nx2, ny2)
            return

        if self.phase == "edit" and self.cur_draw and self.sel_box:
            sx1, sy1, sx2, sy2 = self.sel_box
            cx = max(sx1, min(sx2, event.x))
            cy = max(sy1, min(sy2, event.y))
            self.cur_draw["x2"] = cx
            self.cur_draw["y2"] = cy

            if self.tool in ("rect", "oval", "arrow") and self.cur_canvas_item:
                self.canvas.coords(self.cur_canvas_item, self.cur_draw["x1"], self.cur_draw["y1"], cx, cy)
            elif self.tool == "pen":
                px, py = self.cur_draw["pts"][-1]
                cid = self.canvas.create_line(px, py, cx, cy, fill=self.draw_color, width=3, capstyle=tk.ROUND)
                self.cur_draw["cids"].append(cid)
                self.cur_draw["pts"].append((cx, cy))
            elif self.tool in ("highlight", "mosaic"):
                self._brush(cx, cy)

    def _on_release(self, event) -> None:
        if self.editor and self.editor_drag:
            self._editor_mouse(event, "<ButtonRelease-1>")
            return
        if self.phase == "select" and self.dragging:
            self.dragging = False
            self._set_loupe_visible(False)

            if self.drag_moved:
                x1 = max(0, min(self.start_x, event.x))
                y1 = max(0, min(self.start_y, event.y))
                x2 = min(self.vw, max(self.start_x, event.x))
                y2 = min(self.vh, max(self.start_y, event.y))
            elif self.hover_win_box:
                # Single click selects the auto-detected window!
                x1, y1, x2, y2 = self.hover_win_box
            else:
                self._close("未选中有效区域，已取消。")
                return

            if x2 - x1 < 10 or y2 - y1 < 10:
                self._close("选区过小，已取消。")
                return

            self.sel_box = (x1, y1, x2, y2)
            self.phase = "edit"
            if self.scroll_only:
                self._start_scroll()
                return
            self.canvas.configure(cursor="arrow")
            self._update_mask_and_box(x1, y1, x2, y2)
            self._position_toolbar(x1, y1, x2, y2)
            self._paint_toolbar()
            return

        if self.phase == "edit" and self.tool == "move":
            if not self.resize_mode:
                return
            self.resize_mode = None
            if self.sel_box:
                self._update_mask_and_box(*self.sel_box)
            return

        if self.phase == "edit" and self.cur_draw:
            if self.cur_canvas_item is not None:
                self.cur_draw["cids"].append(self.cur_canvas_item)
                self.cur_canvas_item = None
            if self.tool in ("highlight", "mosaic"):
                self._on_drag(event)
                area = self.brush_mask.getbbox()
                self.cur_draw.update(x=self.sel_box[0]+area[0], y=self.sel_box[1]+area[1],
                                     patch=self.brush_source.crop(area), mask=self.brush_mask.crop(area))
                self.brush_mask = self.brush_source = None
            for cid in self.cur_draw.pop("cids"):
                self.canvas.delete(cid)
            self.annotations.append(self.cur_draw)
            self.cur_draw = None
            self._refresh()

    def _on_double_click(self, event):
        if self.phase == "edit" and self.tool == "move" and not self._toolbar_at(event.x, event.y):
            self._action_copy()
        else:
            self._on_press(event)

    def _blit(self, source, box, dest):
        self.tk.call(str(self.screen), "copy", str(source), "-from", *box, "-to", *dest)

    def _reveal(self, box):
        # Only transfer the strips that changed while dragging the selection.
        old = self.visible_box
        if old == box:
            return
        self.visible_box = box
        for area, other, source in ((old, box, self.dim), (box, old, self.tk_full)):
            if not area:
                continue
            l, t, r, b = area
            if not other or r <= other[0] or b <= other[1] or l >= other[2] or t >= other[3]:
                self._blit(source, area, (l, t))
                continue
            a, c, e, f = other
            top, bottom = max(t, c), min(b, f)
            for part in ((l,t,r,top), (l,bottom,r,b), (l,top,a,bottom), (e,top,r,bottom)):
                if part[0] < part[2] and part[1] < part[3]:
                    self._blit(source, part, part[:2])

    def _show_handles(self, show):
        for item in self.handles:
            self.canvas.itemconfigure(item, state=tk.NORMAL if show else tk.HIDDEN)

    def _update_box_fast(self, x1, y1, x2, y2):
        if self.drag_moved or self.phase == 'edit':
            self._reveal((x1, y1, x2, y2))
        self.canvas.itemconfigure(self.border_item, state=tk.NORMAL)
        self.canvas.coords(self.border_item, x1-1, y1-1, x2, y2)
        label = f"{x2-x1} × {y2-y1}"
        width = int(self.badge_font.getlength(label)) + 20
        badge = Image.new("RGBA", (width, 25))
        draw = ImageDraw.Draw(badge)
        draw.rounded_rectangle((0, 0, width-1, 24), 7, "#202b40")
        draw.text((width//2, 12), label, "white", self.badge_font, anchor="mm")
        self.badge = ImageTk.PhotoImage(badge)
        self.canvas.itemconfigure(self.info_bg, image=self.badge, state=tk.NORMAL)
        self.canvas.coords(self.info_bg, min(x1, self.vw-width), y1-33 if y1 >= 33 else y1+6)

    def _update_mask_and_box(self, x1, y1, x2, y2):
        self._update_box_fast(x1, y1, x2, y2)
        mx, my = (x1+x2)//2, (y1+y2)//2
        points = [(x1,y1),(mx,y1),(x2,y1),(x2,my),(x2,y2),(mx,y2),(x1,y2),(x1,my)]
        for item, (x,y) in zip(self.handles, points):
            self.canvas.coords(item, x-4, y-4, x+4, y+4)
        self._show_handles(self.tool == "move")
        self._refresh()

    def _position_toolbar(self, x1, y1, x2, y2):
        x = max(0, min((x1+x2-bar.WIDTH)//2, self.vw-bar.WIDTH))
        y = y2+3
        if y+bar.HEIGHT > self.vh:
            y = y1-bar.HEIGHT-3 if y1 >= bar.HEIGHT+3 else y2-bar.HEIGHT-6
        if y < y1 and y1 >= 33:
            self.canvas.coords(self.info_bg, x1+6, y1+6)
        self.toolbar_pos = (x, y)
        self.canvas.coords(self.toolbar_id, x, y)

    def _toolbar_at(self, x, y):
        if self.toolbar_pos:
            x -= self.toolbar_pos[0]
            y -= self.toolbar_pos[1]
            if 6 <= y <= 48 and 6 <= x <= bar.WIDTH-6:
                return next((k for k,(l,r) in bar.ITEMS.items() if l <= x < r), "gap")
        return None

    def _paint_toolbar(self):
        key = self.toolbar_hover
        self.toolbar_photo = ImageTk.PhotoImage(bar.render(self.tool, self.draw_color, key))
        self.canvas.itemconfigure(self.toolbar_id, image=self.toolbar_photo)
        self.canvas.itemconfigure(self.tip, state=tk.HIDDEN)
        self.canvas.itemconfigure(self.tip_bg, state=tk.HIDDEN)
        if key in bar.LABELS:
            x,y = self.toolbar_pos
            x = max(80, min(self.vw-80, x+sum(bar.ITEMS[key])//2))
            self.canvas.coords(self.tip, x, y-14 if y >= 32 else y+68)
            self.canvas.itemconfigure(self.tip, text=bar.LABELS[key], state=tk.NORMAL)
            l,t,r,b = self.canvas.bbox(self.tip)
            self.canvas.coords(self.tip_bg, l-7, t-4, r+7, b+4)
            self.canvas.itemconfigure(self.tip_bg, state=tk.NORMAL)

    def _activate(self, key):
        if key in bar.TOOLS:
            self.tool = key
            self._show_handles(key == "move")
            self._paint_toolbar()
        elif key in bar.ACTIONS:
            {"scroll": self._start_scroll, "undo": self._undo, "copy": self._action_copy, "pin": self._action_pin,
             "save": self._action_save, "close": self._escape}[key]()

    def _escape(self, event=None):
        if self.editor:
            self._finish_text(cancel=True)
        else:
            self._close("已取消截图。")

    def _start_text(self, x, y):
        self.text_anchor = (x, y)
        self.editor_drag = False
        self.editor_paint_id = None
        # Keep native IME, selection and undo behind the canvas. Only the RGBA
        # preview is visible, so the screenshot itself never needs a color key.
        self.editor = tk.Text(self, font=("Microsoft YaHei UI", -18, "bold"),
                              highlightthickness=0, bd=0, padx=5, pady=3,
                              wrap="none", undo=True, width=1, height=1)
        self.editor.lower(self.canvas)
        self.editor.configure(xscrollcommand=self._queue_editor_paint,
                              yscrollcommand=self._queue_editor_paint)
        self.editor_id = self.canvas.create_image(x, y, anchor="nw")
        self.editor.bind("<KeyRelease>", self._queue_editor_paint)
        self.editor.bind("<<Selection>>", self._queue_editor_paint)
        self.editor.bind("<Configure>", self._queue_editor_paint)
        self.editor.bind("<Return>", self._finish_text)
        self.editor.bind("<Shift-Return>", self._newline)
        self.editor.bind("<<Modified>>", self._fit_editor)
        self._fit_editor()
        self.editor.focus_force()

    def _newline(self, event):
        self.editor.insert("insert", "\n")
        return "break"

    def _fit_editor(self, event=None):
        if self.editor:
            if event and (event.widget is not self.editor or not self.editor.edit_modified()):
                return
            self.editor.edit_modified(False)
            lines = self.editor.get("1.0", "end-1c").split("\n")
            width = max(90, int(max(map(self.text_font.getlength, lines)))+28)
            height = 26*len(lines)+8
            l, t, r, b = self.sel_box
            x = max(l, min(self.text_anchor[0], r-width))
            y = max(t, min(self.text_anchor[1], b-height))
            self.text_pos = (x, y)
            self.canvas.coords(self.editor_id, x, y)
            self.editor_size = min(width, r-l), min(height, b-t)
            self.editor.place(x=x, y=y, width=self.editor_size[0], height=self.editor_size[1])
            self._queue_editor_paint()

    def _finish_text(self, event=None, cancel=False):
        if self.editor:
            self._fit_editor()
            text = self.editor.get("1.0", "end-1c")
            self.canvas.delete(self.editor_id)
            if self.editor_paint_id:
                self.after_cancel(self.editor_paint_id)
            self.editor.destroy()
            self.editor = None
            self.editor_photo = None
            self.canvas.focus_set()
            if text.strip() and not cancel:
                x,y = self.text_pos
                self.annotations.append(dict(type="text", x=x+5, y=y+3, text=text, color=self.draw_color))
                self._refresh()
        return "break"

    def _undo(self):
        if self.annotations and not self.cur_draw:
            self.annotations.pop()
            self._refresh()

    def _display(self, img, x, y):
        photo = ImageTk.PhotoImage(img)
        self._blit(photo, (0, 0, *img.size), (x, y))

    def _refresh(self):
        self.preview = self._render()
        if self.annotations or getattr(self, "had_annotations", False):
            self._display(self.preview, *self.sel_box[:2])
        self.had_annotations = bool(self.annotations)

    def _begin_brush(self):
        self.brush_mask = Image.new("L", self.preview.size)
        if self.tool == "mosaic":
            # Each tile is replaced by its mean color, including partial edge tiles.
            block = self.BLOCK
            small = self.preview.reduce(block)
            self.brush_source = small.resize((small.width*block, small.height*block),
                                             Image.Resampling.NEAREST)
        else:
            self.brush_source = Image.new("RGB", self.preview.size, self.draw_color)

    def _brush(self, x, y):
        a = self.cur_draw
        px, py = a["pts"][-1]
        a["pts"].append((x, y))
        l,t,r,b = self.sel_box
        mosaic = self.tool == "mosaic"
        radius = 16 if mosaic else 7
        opacity = 255 if mosaic else 105
        mask = ImageDraw.Draw(self.brush_mask)
        mask.line((px-l,py-t,x-l,y-t), fill=opacity, width=radius*2, joint="curve")
        mask.ellipse((x-l-radius,y-t-radius,x-l+radius,y-t+radius), fill=opacity)
        box = (max(l,min(px,x)-radius-1), max(t,min(py,y)-radius-1),
               min(r,max(px,x)+radius+2), min(b,max(py,y)+radius+2))
        area = (box[0]-l,box[1]-t,box[2]-l,box[3]-t)
        patch = self.preview.crop(area)
        patch.paste(self.brush_source.crop(area), (0,0), self.brush_mask.crop(area))
        self._display(patch, *box[:2])

    def _compose_final_image(self):
        self._finish_text()
        return self.preview

    def _render(self):
        x1, y1, x2, y2 = self.sel_box
        img = self.full_img.crop(self.sel_box)
        draw = ImageDraw.Draw(img)
        for a in self.annotations:
            t = a["type"]
            col = a["color"]
            if t == "rect":
                rx1, ry1 = min(a["x1"], a["x2"]) - x1, min(a["y1"], a["y2"]) - y1
                rx2, ry2 = max(a["x1"], a["x2"]) - x1, max(a["y1"], a["y2"]) - y1
                draw.rectangle([rx1, ry1, rx2, ry2], outline=col, width=3)
            elif t == "oval":
                rx1, ry1 = min(a["x1"], a["x2"]) - x1, min(a["y1"], a["y2"]) - y1
                rx2, ry2 = max(a["x1"], a["x2"]) - x1, max(a["y1"], a["y2"]) - y1
                draw.ellipse([rx1, ry1, rx2, ry2], outline=col, width=3)
            elif t == "arrow":
                ax1, ay1 = a["x1"] - x1, a["y1"] - y1
                ax2, ay2 = a["x2"] - x1, a["y2"] - y1
                draw.line([ax1, ay1, ax2, ay2], fill=col, width=3)
                ang = math.atan2(ay2 - ay1, ax2 - ax1)
                head = 14
                p1 = (ax2 - head * math.cos(ang - 0.45), ay2 - head * math.sin(ang - 0.45))
                p2 = (ax2 - head * math.cos(ang + 0.45), ay2 - head * math.sin(ang + 0.45))
                draw.polygon([(ax2, ay2), p1, p2], fill=col)
            elif t == "pen":
                pts = [(px - x1, py - y1) for px, py in a["pts"]]
                if len(pts) >= 2:
                    draw.line(pts, fill=col, width=3, joint="curve")
            elif t in ("highlight", "mosaic"):
                img.paste(a["patch"], (a["x"]-x1, a["y"]-y1), a["mask"])
            elif t == "text":
                for n, line in enumerate(a["text"].split("\n")):
                    draw.text((a["x"]-x1, a["y"]-y1+n*26), line, fill=col, font=self.text_font)
        return img

    def _action_copy(self) -> None:
        if not self.sel_box or self.cur_draw or self.resize_mode:
            return
        copy_image_to_clipboard(self._compose_final_image())
        self._close("截图已复制到剪贴板，可直接 Ctrl+V 粘贴！")

    def _action_save(self) -> None:
        if not self.sel_box or self.cur_draw or self.resize_mode:
            return
        img = self._compose_final_image()
        os.makedirs(self.default_save_dir, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self,
            initialdir=self.default_save_dir,
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg")],
            initialfile=f"SNIP_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png",
        )
        if path:
            img.save(path)
            self._close(f"截图已保存：{os.path.basename(path)}")

    def _action_pin(self) -> None:
        if not self.sel_box or self.cur_draw or self.resize_mode:
            return
        x1, y1, _, _ = self.sel_box
        img = self._compose_final_image()
        PinnedWindow(self.master, img, is_text=False, pos_x=self.vx + x1, pos_y=self.vy + y1)
        self._close("已原位贴图到屏幕（左键拖拽 · 滚轮缩放 · 双击/Esc 关闭）。")

    def destroy(self):
        self._cancel_loupe_timer()
        if self.editor and self.editor_paint_id:
            self.after_cancel(self.editor_paint_id)
        super().destroy()
        # Tk children retain their master. Break those cycles and release the
        # full desktop buffers on the Tk thread, even when a callback still holds us.
        self.canvas = self.editor = None
        self.screen = self.tk_full = self.dim = self.full_img = None
        self.preview = self.brush_mask = self.brush_source = None
        self.toolbar_photo = self.editor_photo = self.badge = self.tk_loupe = None
        self.annotations.clear()
        self.cur_draw = None

    def _close(self, msg: str) -> None:
        self.destroy()
        self.on_done(msg)

    def _editor_mouse(self, event, sequence):
        self.editor_drag = sequence != "<ButtonRelease-1>"
        x, y = self.text_pos
        self.editor.event_generate(sequence, x=event.x-x, y=event.y-y)
        self._queue_editor_paint()

    def _queue_editor_paint(self, *_):
        if self.editor and not self.editor_paint_id:
            self.editor_paint_id = self.after_idle(self._paint_editor)

    def _paint_editor(self):
        field = self.editor
        if not field:
            return
        self.editor_paint_id = None
        w, h = self.editor_size
        layer = Image.new("RGBA", (w, h))
        draw = ImageDraw.Draw(layer)
        selection = field.tag_ranges("sel")
        first = int(field.index("@0,0").split(".")[0])
        last = int(field.index(f"@0,{h-1}").split(".")[0])
        caret = field.index("insert")
        for n in range(first, last + 1):
            start, end = f"{n}.0", f"{n}.end"
            bounds = field.dlineinfo(start)
            if not bounds:
                continue
            left, y = bounds[:2]
            if selection and field.compare(selection[0], "<", end) and field.compare(selection[1], ">", start):
                a, b = left, w
                if field.compare(selection[0], ">", start):
                    a += self.text_font.getlength(field.get(start, selection[0]))
                if field.compare(selection[1], "<", end):
                    b = left + self.text_font.getlength(field.get(start, selection[1]))
                draw.rectangle((a, y, b, y+24), fill="#bcd9ff")
            draw.text((left, y), field.get(start, end), fill=self.draw_color, font=self.text_font)
            if caret.startswith(f"{n}."):
                cx = left + round(self.text_font.getlength(field.get(start, caret)))
                draw.line((cx, y, cx, y+21), fill=bar.BLUE, width=2)
        draw.rectangle((0, 0, w-1, h-1), outline=bar.BLUE)
        self.editor_photo = ImageTk.PhotoImage(layer)
        self.canvas.itemconfigure(self.editor_id, image=self.editor_photo)

    def _start_scroll(self):
        x, y, r, b = self.sel_box
        if r-x < 80 or b-y < 120 or (r-x)*(b-y) > MAX_PIXELS:
            messagebox.showinfo("滚动截图", "请框选至少 80 × 120 像素的内容区，避开工具栏和滚动条。", parent=self)
            if not self.scroll_only:
                return
            self.phase = "select"
            self.drag_moved = False
            self.sel_box = self.hover_win_box = None
            self._reveal((0, 0, self.vw, self.vh))
            for item in (self.border_item, self.info_bg):
                self.canvas.itemconfigure(item, state=tk.HIDDEN)
            return
        if self.annotations and not messagebox.askyesno(
                "滚动截图", "将从原始选区开始拼接，不保留已有标注。是否继续？", parent=self):
            return
        first = self.full_img.crop(self.sel_box)
        box = (x+self.vx, y+self.vy, r+self.vx, b+self.vy)
        self.destroy()
        ScrollCapture(self.master, box, first, self.default_save_dir, self.on_done)
