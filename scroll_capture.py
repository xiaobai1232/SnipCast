"""Vertical screenshot stitching for manually scrolled Windows applications."""
from bisect import bisect_right
from collections import Counter
import ctypes
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageChops, ImageGrab, ImageTk

from snip_panel import Art, BG, BLUE, INK, LINE, SUB
from win_utils import copy_image_to_clipboard, get_virtual_screen_bounds


def pixel_limit(memory_gib):
    for minimum, millions in ((64, 300), (32, 200), (16, 100), (8, 50)):
        if memory_gib >= minimum:
            return millions * 1_000_000
    return 32_000_000


def installed_memory_gib():
    # Installed capacity avoids dropping a tier due to hardware-reserved RAM.
    kib = ctypes.c_ulonglong()
    try:
        if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kib)):
            return kib.value / (1024 ** 2)
    except (AttributeError, OSError):
        pass
    return 0


MAX_PIXELS = pixel_limit(installed_memory_gib())


def action(parent, title, command, scale, primary=False, width=92):
    """Use the launcher artwork for both floating and preview actions."""
    button = tk.Button(parent, command=command, bd=0, highlightthickness=0, relief="flat",
                       bg="white", activebackground="white", cursor="hand2", padx=0, pady=0)
    images = []
    for hot in (False, True):
        art = Art(width, 34, "white")
        fill = ("#194bcc" if hot else BLUE) if primary else ("#eaf1ff" if hot else BG)
        art.box(0, 0, width, 34, 9, fill)
        art.text(width/2, 17, title, 13, "white" if primary else INK, True, True)
        images.append(ImageTk.PhotoImage(art.render(scale)))
    button.configure(image=images[0])
    button.bind("<Enter>", lambda e: button.configure(image=images[1]))
    button.bind("<Leave>", lambda e: button.configure(image=images[0]))
    return button


def sample(image):
    # Preserve vertical resolution. Exclude scrollbar and outer window edges.
    w, h = image.size
    return image.crop((3, 0, w-min(18, w//12), h)).convert("L").resize(
        (128, h), Image.Resampling.BOX)


def _votes(old, new):
    """Use unique strips across columns so repeated folder icons cannot win alone."""
    w, h = old.size
    votes = Counter()
    for x in range(0, w, 16):
        positions = {}
        data = old.crop((x, 0, x+16, h)).tobytes()
        for i in range(0, len(data)-80, 16):
            key = data[i:i+96]
            positions[key] = None if key in positions else i
        data = new.crop((x, 0, x+16, h)).tobytes()
        for i in range(0, len(data)-80, 16):
            before = positions.get(data[i:i+96])
            if before is not None and before != i:
                votes[(before-i)//16] += 1
    return votes


def _edges(image):
    # Uniform row backgrounds (hover, active line) should carry no weight.
    return ImageChops.difference(image, ImageChops.offset(image, 1, 0))


def estimate_shift(old, new):
    """Return signed movement using changed text edges, ignoring fixed UI."""
    w, h = old.size
    edges_old, edges_new = _edges(old), _edges(new)
    changed = ImageChops.difference(edges_old, edges_new).point(lambda v: 255 if v >= 12 else 0)
    bounds = changed.getbbox()
    if not bounds or bounds[3]-bounds[1] <= min(36, h//6):
        return 0
    votes = _votes(old, new)
    if not votes:
        votes = _votes(edges_old.point(lambda v: v//16), edges_new.point(lambda v: v//16))
    candidates = []
    for shift, count in votes.most_common(8):
        overlap = h-abs(shift)
        if count < 6 or overlap < max(48, h//5):
            continue
        margin = overlap//6
        top = max(0, -shift)+margin
        bottom = min(h, h-shift)-margin
        area = (0, top, w, bottom)
        mask = changed.crop(area)
        total = mask.histogram()[255]
        if total < 20:
            continue
        ref = edges_old.crop((0, top+shift, w, bottom+shift))
        diff = ImageChops.difference(ref, edges_new.crop(area))
        matched = sum(diff.histogram(mask)[:9])
        if matched >= total*0.68:
            candidates.append((matched/total, count, shift))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    score, count, shift = candidates[0]
    if len(candidates) > 1:
        other, support, _ = candidates[1]
        if score-other < 0.05 and support >= count*0.75:
            return None
    return shift


class Strip:
    """Only keep completed rows plus one full viewport, never re-encode pixels."""
    def __init__(self, image):
        self.last = image
        self.reference = sample(image)
        self.tracked = self.reference
        self.behind = 0
        self.chunks = []
        self.start = 0
        self.height = image.height
        self.warning = ""

    def append(self, frame, small):
        # Always try the saved endpoint first. When scrolling back across
        # several pages, track the distance to it without appending duplicates.
        shift = estimate_shift(self.reference, small)
        if shift is None and self.behind:
            delta = estimate_shift(self.tracked, small)
            if delta is not None:
                shift = delta-self.behind
        if shift is None:
            self.warning = "未找到重叠内容，请逐格向上滚动"
            return
        if shift <= 0:
            self.behind = -shift
            self.tracked = small
            self.warning = ""
            return
        w, h = frame.size
        if w*(self.height+shift) > MAX_PIXELS:
            self.warning = f"已达 {MAX_PIXELS//10_000} 万像素上限"
            return
        # Cut both images at the same content row. A frozen heading stays
        # on the first page and a fixed footer only appears on the last.
        seam = (h+shift)//2
        self.chunks.append(self.last.crop((0, self.start, w, seam)))
        self.start = seam-shift
        self.last, self.reference = frame, small
        self.behind = 0
        self.tracked = small
        self.height += shift
        self.warning = ""

    def compose(self):
        return StripView(self).rows(0, self.height)


class StripView:
    """Index the original pieces without copying pixels, including the unfinished tail."""
    def __init__(self, strip):
        self.size = strip.last.width, strip.height
        self.pieces = [*strip.chunks, strip.last]
        self.starts = [0]
        for piece in strip.chunks:
            self.starts.append(self.starts[-1] + piece.height)
        self.tail_offset = strip.start

    def rows(self, first, end):
        width, height = self.size
        begin = first
        result = Image.new("RGB", (width, end-first))
        index = bisect_right(self.starts, first)-1
        while first < end:
            tail = index == len(self.starts)-1
            stop = min(end, height if tail else self.starts[index+1])
            y = first-self.starts[index] + (self.tail_offset if tail else 0)
            part = self.pieces[index].crop((0, y, width, y+stop-first))
            result.paste(part, (0, first-begin))
            first = stop
            index += 1
        return result

    def tile(self, size, first, end):
        """Use a common sampling grid and filter margins across tile boundaries."""
        w, h = self.size
        if size == self.size:
            return self.rows(first, end)
        ratio = h / size[1]
        lo = max(0, math.floor((first-3)*ratio))
        hi = min(h, math.ceil((end+3)*ratio))
        source = self.rows(lo, hi)
        if size[0] != w:
            source = source.resize((size[0], hi-lo), Image.Resampling.LANCZOS)
        return source.resize((size[0], end-first), Image.Resampling.LANCZOS,
                             box=(0, first*ratio-lo, size[0], min(hi-lo, end*ratio-lo)))


class ScrollCapture:
    """Poll a user-selected rectangle while the source app receives the wheel."""
    def __init__(self, root, box, first, folder, done):
        self.root, self.box, self.folder, self.done = root, box, folder, done
        self.strip = Strip(first)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.job = None
        self.timer = None
        self.finishing = False
        self.failure = ""
        x, y, r, b = box
        vx, vy, vw, vh = get_virtual_screen_bounds()
        self.border = tk.Toplevel(root)
        self.border.overrideredirect(True)
        self.border.attributes("-topmost", True)
        self.border.attributes("-transparentcolor", "#010203")
        self.border.configure(bg="#010203", highlightbackground=BLUE, highlightthickness=2)
        self.border.geometry(f"{r-x+4}x{b-y+4}+{x-2}+{y-2}")

        self.bar = tk.Toplevel(root)
        self.bar.withdraw()
        self.bar.overrideredirect(True)
        self.bar.attributes("-topmost", True)
        self.preview = None
        self.scale = max(1, min(2, root.winfo_fpixels("1i")/96))
        px = self.px
        self.bar.configure(bg="white", highlightbackground=LINE, highlightthickness=1)
        self.label = tk.Label(self.bar, bg="white", fg=INK, width=36,
                              font=("Microsoft YaHei UI", -px(13)), anchor="w")
        self.label.pack(side="left", padx=px(12))
        for text, cmd in (("取消", self.cancel), ("完成", self.finish)):
            action(self.bar, text, cmd, self.scale, text == "完成", 58).pack(
                side="left", padx=(0, px(6)), pady=px(6))
        self.bar.update_idletasks()
        bw, bh = self.bar.winfo_reqwidth(), self.bar.winfo_reqheight()
        left = max(vx, min((x+r-bw)//2, vx+vw-bw))
        if b+bh+4 <= vy+vh:
            top = b+4
        elif y-bh-4 >= vy:
            top = y-bh-4
        else:
            # Default ImageGrab excludes layered windows on Windows.
            self.bar.attributes("-alpha", 0.98)
            top = b-bh-4
        self.bar.geometry(f"+{left}+{top}")
        self.bar.deiconify()
        self.bar.bind("<Escape>", lambda e: self.cancel())
        self._status()
        self.timer = root.after(100, self._poll)

    def px(self, value):
        return round(value*self.scale)

    def _status(self):
        note = self.failure or self.strip.warning
        if not note:
            if self.strip.behind:
                note = f"已截过此处，再向下滚 {self.strip.behind} px"
            elif self.strip.chunks:
                note = "已接上，可继续向下滚动"
            else:
                note = "请向下滚动，每次不超过半屏"
        self.label.configure(text=f"{self.strip.height} px   {note}",
                             fg="#ab550d" if self.failure or self.strip.warning else INK)

    @staticmethod
    def _read(box, strip):
        frame = ImageGrab.grab(bbox=box, all_screens=True)
        if frame.size != strip.last.size:
            raise ValueError("Screen dimensions changed")
        small = sample(frame)
        strip.append(frame, small)

    def _poll(self):
        self.timer = None
        if self.job is not None:
            if not self.job.done():
                self.timer = self.root.after(30, self._poll)
                return
            try:
                self.job.result()
                self.failure = ""
            except (OSError, ValueError, MemoryError, RuntimeError):
                self.failure = "取图失败，已保留上次结果"
            self.job = None
            self._status()
            if self.finishing:
                self._preview()
                return
            self.timer = self.root.after(45, self._poll)
            return
        self.job = self.worker.submit(self._read, self.box, self.strip)
        self.timer = self.root.after(30, self._poll)

    def finish(self):
        if self.finishing:
            return
        self.finishing = True
        self.label.configure(text="正在生成长图…")
        if self.timer:
            self.root.after_cancel(self.timer)
        # Queue a final frame even when the previous poll is still in progress.
        self.job = self.worker.submit(self._read, self.box, self.strip)
        self.timer = self.root.after(30, self._poll)

    def cancel(self, message="已取消滚动截图。"):
        if self.timer:
            self.root.after_cancel(self.timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        if self.preview:
            self._close_preview()
        self.border.destroy()
        self.bar.destroy()
        self.strip = self.job = None
        self.done(message)

    def _preview(self):
        self.border.withdraw()
        self.bar.withdraw()
        self.source = StripView(self.strip)
        self.tiles = {}
        self.pending = None
        self.tile_timer = None
        self.layout = None
        warning = self.failure or self.strip.warning
        if not self.strip.chunks:
            warning = "当前仅有首屏" if not warning else "未接上新内容，仅保留首屏"
        elif warning and warning.startswith("未找到"):
            warning = "最后一段未接上，可继续截图补齐"
        self.preview = win = tk.Toplevel(self.root)
        win.withdraw()
        win.title("SnipCast · 长图预览")
        win.configure(bg="white")
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        w, h = self.source.size
        px = self.px
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        width = min(max(px(510), w+px(48)), px(960), sw-48)
        height = min(max(px(390), h+px(150)), sh-px(112))
        win.geometry(f"{width}x{height}+{(sw-width)//2}+{(sh-height)//2}")
        win.minsize(min(width, px(490)), min(height, px(330)))
        head = tk.Frame(win, bg="white")
        head.pack(fill="x", padx=px(16), pady=px(12))
        mark = Art(34, 34, "white")
        mark.box(0, 0, 34, 34, 10, "#eaf1ff")
        mark.glyph("scroll", 7, 7, BLUE, 0.84)
        self.mark = ImageTk.PhotoImage(mark.render(self.scale))
        tk.Label(head, image=self.mark, bd=0, bg="white").pack(side="left")
        tk.Label(head, text="长图预览", bg="white", fg=INK,
                 font=("Microsoft YaHei UI", -px(16), "bold")).pack(side="left", padx=px(10))
        tk.Label(head, text=f"{w} × {h} px", bg="white", fg=SUB,
                 font=("Microsoft YaHei UI", -px(13))).pack(side="left")
        self.fit_all = None
        self.zoom = tk.Button(head, text="查看全图", fg=BLUE, bg="white", activebackground=BG,
                              activeforeground=BLUE, font=("Microsoft YaHei UI", -px(13)),
                              cursor="hand2", relief="flat", bd=0, command=self._toggle_zoom)
        self.zoom.pack(side="right")
        self.percent = tk.Label(head, bg="white", fg=SUB, font=("Segoe UI", -px(13)))
        self.percent.pack(side="right", padx=px(10))

        footer = tk.Frame(win, bg="white")
        footer.pack(side="bottom", fill="x", padx=px(16), pady=px(13))
        action(footer, "继续截图", self._resume, self.scale).pack(side="left")
        for title, command in (("复制长图", self.copy), ("保存 PNG", self.save)):
            action(footer, title, command, self.scale, title == "复制长图").pack(
                side="right", padx=(px(8), 0))
        if warning:
            tk.Label(win, text=warning, fg="#a14d09", bg="white", anchor="w",
                     font=("Microsoft YaHei UI", -px(13))).pack(
                         side="bottom", fill="x", padx=px(18), pady=(px(10), 0))
        self.view = view = tk.Canvas(win, bg=BG, highlightthickness=0)
        view.pack(fill="both", expand=True)
        self.track = tk.Canvas(view, width=px(9), bg=BG, highlightthickness=0, cursor="hand2")
        self.track.bind("<Button-1>", self._seek)
        self.track.bind("<B1-Motion>", self._seek)
        view.configure(yscrollcommand=self._thumb)
        self.redraw = None
        view.bind("<Configure>", self._schedule_render)
        win.bind("<MouseWheel>", lambda e: view.yview_scroll(-round(e.delta/120*px(84)), "units"))
        win.bind("<Control-c>", lambda e: self.copy())
        win.bind("<Control-s>", lambda e: self.save())
        win.bind("<Escape>", lambda e: self.cancel())
        win.deiconify()
        win.focus_force()

    def _thumb(self, first, last):
        if not self.preview:
            return
        self._request_tiles()
        a, b = float(first), float(last)
        if b-a >= 0.99999:
            self.track.place_forget()
            return
        h = self.view.winfo_height()
        self.track.place(relx=1, y=0, anchor="ne", height=h)
        self.track.delete("all")
        length = max(self.px(20), (b-a)*h)
        y = (h-length)*a/(1-(b-a))
        self.track.create_line(self.px(4), y+3, self.px(4), y+length-3,
                               width=self.px(5), fill="#a6b6cd", capstyle="round")

    def _seek(self, event):
        a, b = self.view.yview()
        h = self.view.winfo_height()
        length = max(self.px(20), (b-a)*h)
        self.view.yview_moveto((event.y-length/2)/max(1, h-length)*(1-(b-a)))

    def _toggle_zoom(self):
        self.fit_all = not self.fit_all
        self.zoom.configure(text="适合宽度" if self.fit_all else "查看全图")
        self._schedule_render()

    def _schedule_render(self, event=None):
        if self.redraw:
            self.preview.after_cancel(self.redraw)
        self.redraw = self.preview.after(55, self._render)

    def _render(self):
        self.redraw = None
        view = self.view
        width, height = view.winfo_width(), view.winfo_height()
        w, h = self.source.size
        pad = self.px(16)
        scale = min(1, max(1, width-2*pad)/w)
        if self.fit_all is None:
            # Keep the last few lines visible when a slight reduction suffices.
            self.fit_all = height-2*pad < h*scale <= (height-2*pad)*1.15
            self.zoom.configure(text="适合宽度" if self.fit_all else "查看全图")
        if self.fit_all:
            scale = min(scale, max(1, height-2*pad)/h)
        size = (max(1, round(w*scale)), max(1, round(h*scale)))
        self.percent.configure(text=f"{scale:.1%}" if scale < 0.1 else f"{scale:.0%}")
        left, top = (width-size[0])//2, max(pad, (height-size[1])//2)
        # Bound both the rendered tile and the source rows for overview mode.
        rows = min(384, max(1, 2_000_000 * size[1] // (w*h)))
        self.layout = (size, left, top, rows)
        self._discard_tiles()
        view.delete("all")
        view.create_rectangle(left-1, top-1, left+size[0], top+size[1], outline=LINE)
        view.configure(scrollregion=(0, 0, width, max(height, size[1]+2*pad)),
                       yscrollincrement=1)
        self._request_tiles()

    def _discard_tiles(self):
        if self.pending:
            self.pending[1].cancel()
            self.pending = None
        self.tiles.clear()

    def _request_tiles(self):
        if self.layout and self.tile_timer is None:
            self.tile_timer = self.preview.after_idle(self._paint_tiles)

    def _paint_tiles(self):
        self.tile_timer = None
        size, left, top, rows = self.layout
        view = self.view
        y = int(view.canvasy(0))-top
        first = max(0, y//rows-1)
        end = min(math.ceil(size[1]/rows), math.ceil((y+view.winfo_height())/rows)+1)
        for i in list(self.tiles):
            if not first <= i < end:
                view.delete(self.tiles.pop(i)[0])
        if self.pending:
            i, job = self.pending
            if not job.done():
                self.tile_timer = self.preview.after(10, self._paint_tiles)
                return
            self.pending = None
            if first <= i < end:
                try:
                    photo = ImageTk.PhotoImage(job.result())
                except (MemoryError, OSError, ValueError, tk.TclError):
                    self.percent.configure(text="预览失败")
                    return
                item = view.create_image(left, top+i*rows, anchor="nw", image=photo)
                self.tiles[i] = item, photo
        for i in range(first, end):
            if i not in self.tiles:
                start = i*rows
                self.pending = i, self.worker.submit(self.source.tile, size, start,
                                                     min(start+rows, size[1]))
                self.tile_timer = self.preview.after(10, self._paint_tiles)
                break

    def _close_preview(self):
        for timer in (self.redraw, self.tile_timer):
            if timer:
                self.preview.after_cancel(timer)
        self._discard_tiles()
        self.preview.destroy()
        self.preview = self.source = self.layout = None
        self.mark = self.view = self.track = self.zoom = self.percent = None

    def _resume(self):
        self._close_preview()
        self.finishing = False
        self.border.deiconify()
        self.bar.deiconify()
        self._status()
        self.timer = self.root.after(300, self._poll)

    def copy(self):
        try:
            copied = copy_image_to_clipboard(self.strip.compose())
        except MemoryError:
            copied = False
        if copied:
            self.cancel("长图已复制到剪贴板。")
        else:
            messagebox.showwarning("SnipCast", "剪贴板不可用，请重试或保存 PNG。", parent=self.preview)

    def save(self):
        path = filedialog.asksaveasfilename(parent=self.preview, initialdir=self.folder,
            initialfile=datetime.now().strftime("SCROLL_%Y%m%d_%H%M%S.png"),
            defaultextension=".png", filetypes=[("PNG 图片", "*.png")])
        if path:
            try:
                self.strip.compose().save(path, format="PNG")
            except (OSError, MemoryError) as exc:
                messagebox.showerror("保存失败", str(exc), parent=self.preview)
                return
            self.cancel(f"长图已保存至 {Path(path).name}")
