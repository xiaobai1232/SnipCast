"""Windows native helpers: DPI awareness, virtual screen, window enumeration, clipboard, and global hotkeys."""

import ctypes
import io
import sys
import threading
from ctypes import wintypes

from PIL import Image, ImageGrab


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness on Windows for 1:1 physical pixel coords."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the full Windows virtual screen."""
    user32 = ctypes.windll.user32
    left = user32.GetSystemMetrics(76)    # SM_XVIRTUALSCREEN
    top = user32.GetSystemMetrics(77)     # SM_YVIRTUALSCREEN
    width = user32.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
    height = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    return left, top, width, height


def enum_visible_windows() -> list[tuple[int, int, int, int]]:
    """Return visible top-level app window rects [(left, top, right, bottom), ...] in Z-order."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    SKIP_CLASSES = {"WorkerW", "Progman", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}
    rects: list[tuple[int, int, int, int]] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex_style & WS_EX_TOOLWINDOW:
            return True
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        if cls_buf.value in SKIP_CLASSES:
            return True
        title_len = user32.GetWindowTextLengthW(hwnd)
        if title_len == 0:
            return True
        # Skip cloaked UWP/background windows
        cloaked = ctypes.c_int(0)
        DWMWA_CLOAKED = 14
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
            if cloaked.value != 0:
                return True
        # Prefer DWM extended frame bounds (excludes invisible drop-shadow padding)
        rect = wintypes.RECT()
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        res = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect))
        if res != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w >= 24 and h >= 24:
            rects.append((rect.left, rect.top, rect.right, rect.bottom))
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return rects


def copy_image_to_clipboard(img: Image.Image) -> bool:
    """Copy a PIL Image to the Windows clipboard as CF_DIB."""
    output = io.BytesIO()
    img.convert("RGB").save(output, "BMP")
    data = output.getvalue()[14:]  # strip 14-byte BMP file header -> BITMAPINFOHEADER + pixels
    output.close()

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    CF_DIB = 8
    GMEM_MOVEABLE = 0x0002

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h_mem:
        return False
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return False
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(h_mem)

    user32.SetClipboardData.restype = wintypes.HANDLE
    try:
        if not user32.OpenClipboard(None):
            return False
        try:
            if not user32.EmptyClipboard() or not user32.SetClipboardData(CF_DIB, h_mem):
                return False
            h_mem = None  # The clipboard now owns the allocated bitmap.
            return True
        finally:
            user32.CloseClipboard()
    finally:
        if h_mem:
            kernel32.GlobalFree(h_mem)


def copy_text_to_clipboard(root, text: str) -> None:
    """Copy plain text to the clipboard using Tkinter."""
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update_idletasks()


def grab_clipboard_content(root) -> tuple[str, Image.Image | str | None]:
    """Return ('image', Image) or ('text', str) or ('empty', None) from clipboard."""
    try:
        clip = ImageGrab.grabclipboard()
        if isinstance(clip, Image.Image):
            return "image", clip
        if isinstance(clip, list) and clip:
            for p in clip:
                if isinstance(p, str) and p.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
                    return "image", Image.open(p).convert("RGBA")
    except Exception:
        pass
    try:
        text = root.clipboard_get()
        if text and text.strip():
            return "text", text
    except Exception:
        pass
    return "empty", None


class GlobalHotkeyManager:
    """Lightweight Windows RegisterHotKey loop running on a daemon thread."""

    MOD_SHIFT = 0x0004
    VK_F1 = 0x70
    VK_F3 = 0x72
    VK_F9 = 0x78
    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012

    def __init__(self, root, callbacks: dict[int, callable]):
        self.root = root
        self.callbacks = callbacks
        self.thread_id = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self.thread_id = kernel32.GetCurrentThreadId()

        registered = []
        bindings = (
            (1, 0, self.VK_F1),
            (2, 0, self.VK_F3),
            (3, 0, self.VK_F9),
            (4, self.MOD_SHIFT, self.VK_F1),
        )
        for hk_id, modifiers, vk in bindings:
            if user32.RegisterHotKey(None, hk_id, modifiers, vk):
                registered.append(hk_id)

        msg = wintypes.MSG()
        while not self._stop.is_set():
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == self.WM_HOTKEY:
                hk_id = int(msg.wParam)
                cb = self.callbacks.get(hk_id)
                if cb:
                    self.root.after(0, cb)

        for hk_id in registered:
            user32.UnregisterHotKey(None, hk_id)

    def stop(self) -> None:
        self._stop.set()
        if sys.platform == "win32" and self.thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
            except Exception:
                pass
