#pragma once
#include "core.hpp"
constexpr Pixel blue = 0x255ddd, ink = 0x19263d, sub = 0x596a83, bg = 0xf4f6fa, ice = 0xe6efff,
                white = 0xffffff;
HWND mainWin;
HINSTANCE instance;
Str status = L"就绪 · 已启用全局快捷键", lastFile;
bool border = true, mouse = true, gif = false;
int fps = 30;
void refresh(HWND w) {
    if (w)
        InvalidateRect(w, nullptr, FALSE);
}
void say(Str s) {
    status = s;
    refresh(mainWin);
}
void warn(Str s) { MessageBox(nullptr, s.c_str(), L"SnipCast", MB_ICONWARNING | MB_TOPMOST); }
POINT pt(LPARAM l) { return {GET_X_LPARAM(l), GET_Y_LPARAM(l)}; }
RECT client(HWND w) {
    RECT r;
    GetClientRect(w, &r);
    return r;
}
void place(HWND w, RECT r) {
    SetWindowPos(w, HWND_TOPMOST, r.left, r.top, width(r), height(r), SWP_SHOWWINDOW | SWP_NOACTIVATE);
}
RECT nearBox(RECT r, int w, int h) {
    MONITORINFO m{sizeof(m)};
    GetMonitorInfo(MonitorFromRect(&r, MONITOR_DEFAULTTONEAREST), &m);
    RECT d = m.rcMonitor;
    int x = clamp(int((r.left + r.right - w) / 2), int(d.left), max(int(d.left), int(d.right) - w));
    int y = r.bottom + 8 + h <= d.bottom ? r.bottom + 8 : r.top - 8 - h;
    if (y < d.top)
        y = min(r.bottom, d.bottom) - h - 8;
    return rect(x, max(int(d.top), y), w, h);
}
HWND popup(WNDPROC proc, void *data = nullptr, DWORD ex = 0, DWORD style = WS_POPUP) {
    wchar_t cls[64];
    swprintf_s(cls, 64, L"SnipCast_%p", proc);
    WNDCLASS wc{};
    wc.style = CS_DBLCLKS;
    wc.lpfnWndProc = proc;
    wc.hInstance = instance;
    wc.lpszClassName = cls;
    wc.hIcon = LoadIcon(instance, MAKEINTRESOURCE(1));
    wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
    RegisterClass(&wc);
    auto w = CreateWindowEx(WS_EX_TOOLWINDOW | ex, cls, L"SnipCast", style, 0, 0, 1, 1, nullptr, nullptr,
                            instance, nullptr);
    if (!w)
        throw E_FAIL;
    SetWindowLongPtr(w, GWLP_USERDATA, (LONG_PTR)data);
    return w;
}
struct Paint {
    HWND win;
    PAINTSTRUCT ps{};
    HDC dc;
    Paint(HWND w) : win(w), dc(BeginPaint(w, &ps)) {}
    ~Paint() { EndPaint(win, &ps); }
};
ComPtr<ID2D1Factory> factory;
ComPtr<IDWriteFactory> fonts;
struct Draw {
    ComPtr<ID2D1DCRenderTarget> rt;
    ComPtr<ID2D1SolidColorBrush> brush;
    Draw(HDC dc, RECT r) {
        if (!factory)
            check(D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, factory.GetAddressOf()));
        if (!fonts)
            check(DWriteCreateFactory(DWRITE_FACTORY_TYPE_ISOLATED, __uuidof(IDWriteFactory),
                                      (IUnknown **)fonts.GetAddressOf()));
        auto props = D2D1::RenderTargetProperties(
            D2D1_RENDER_TARGET_TYPE_SOFTWARE,
            D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_IGNORE), 96, 96);
        check(factory->CreateDCRenderTarget(&props, &rt));
        check(rt->BindDC(dc, &r));
        rt->BeginDraw();
        check(rt->CreateSolidColorBrush(D2D1::ColorF(0U), &brush));
    }
    ~Draw() { rt->EndDraw(); }
    auto color(Pixel c, float alpha = 1) {
        brush->SetColor(D2D1::ColorF(c, alpha));
        return brush.Get();
    }
    static D2D1_RECT_F box(RECT r) {
        return {(float)r.left, (float)r.top, (float)r.right, (float)r.bottom};
    }
    void fill(RECT r, Pixel c, float radius = 0, float a = 1) {
        if (width(r) > 0 && height(r) > 0)
            rt->FillRoundedRectangle({box(r), radius, radius}, color(c, a));
    }
    void text(RECT r, const Str &s, int sz = 14, Pixel c = ink, bool bold = false, bool left = false) {
        ComPtr<IDWriteTextFormat> fmt;
        check(fonts->CreateTextFormat(
            L"Microsoft YaHei UI", nullptr, bold ? DWRITE_FONT_WEIGHT_BOLD : DWRITE_FONT_WEIGHT_NORMAL,
            DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, sz, L"zh-cn", &fmt));
        fmt->SetTextAlignment(left ? DWRITE_TEXT_ALIGNMENT_LEADING : DWRITE_TEXT_ALIGNMENT_CENTER);
        fmt->SetParagraphAlignment(left ? DWRITE_PARAGRAPH_ALIGNMENT_NEAR
                                        : DWRITE_PARAGRAPH_ALIGNMENT_CENTER);
        if (!left)
            fmt->SetWordWrapping(DWRITE_WORD_WRAPPING_NO_WRAP);
        rt->DrawText(s.data(), UINT(s.size()), fmt.Get(), box(r), color(c), D2D1_DRAW_TEXT_OPTIONS_CLIP);
    }
    void line(float x, float y, float u, float v, Pixel c, float thick = 2, float opacity = 1) {
        rt->DrawLine({x, y}, {u, v}, color(c, opacity), thick);
    }
    void button(RECT r, Str s, bool hot = false, Pixel fillColor = bg) {
        fill(r, hot ? blue : fillColor, 8);
        text(r, s, 14, hot ? white : ink, true);
    }
};
RECT sorted(POINT a, POINT b) { return {min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)}; }
struct Pin {
    Str originalText;
    Pic pic;
    POINT grab{};
    double zoom = 1;
    static LRESULT CALLBACK proc(HWND w, UINT m, WPARAM k, LPARAM l) {
        auto p = (Pin *)GetWindowLongPtr(w, GWLP_USERDATA);
        if (!p)
            return DefWindowProc(w, m, k, l);
        try {
            switch (m) {
            case WM_PAINT: {
                Paint q(w);
                p->pic->scale(q.dc, client(w));
                return 0;
            }
            case WM_LBUTTONDOWN:
                p->grab = pt(l);
                SetCapture(w);
                return 0;
            case WM_LBUTTONUP:
                ReleaseCapture();
                return 0;
            case WM_MOUSEMOVE:
                if (GetCapture() == w) {
                    POINT pos;
                    GetCursorPos(&pos);
                    SetWindowPos(w, nullptr, pos.x - p->grab.x, pos.y - p->grab.y, 0, 0,
                                 SWP_NOSIZE | SWP_NOZORDER);
                }
                return 0;
            case WM_MOUSEWHEEL:
                p->zoom = clamp(p->zoom * (GET_WHEEL_DELTA_WPARAM(k) > 0 ? 1.1 : 1 / 1.1), .2, 4.);
                SetWindowPos(w, nullptr, 0, 0, max(1, int(p->pic->w * p->zoom)),
                             max(1, int(p->pic->h * p->zoom)), SWP_NOMOVE | SWP_NOZORDER);
                refresh(w);
                return 0;
            case WM_KEYDOWN:
                if (k == VK_ESCAPE)
                    DestroyWindow(w);
                else if (k == 'C' && GetKeyState(VK_CONTROL) < 0)
                    copyImage(w, *p->pic);
                return 0;
            case WM_LBUTTONDBLCLK:
                DestroyWindow(w);
                return 0;
            case WM_RBUTTONUP: {
                HMENU menu = CreatePopupMenu();
                const wchar_t *entries[] = {L"复制",       L"保存 PNG",   L"原始大小", L"不透明",
                                            L"透明度 75%", L"透明度 45%", L"关闭"};
                for (int i = 0; i < 7; i++)
                    AppendMenu(menu, 0, i + 1, entries[i]);
                POINT pos;
                GetCursorPos(&pos);
                int cmd = TrackPopupMenu(menu, TPM_RETURNCMD, pos.x, pos.y, 0, w, nullptr);
                DestroyMenu(menu);
                if (cmd == 1) {
                    if (p->originalText.empty())
                        copyImage(w, *p->pic);
                    else
                        clipboard(w, CF_UNICODETEXT, p->originalText.c_str(),
                                  (p->originalText.size() + 1) * 2);
                }
                if (cmd == 2)
                    saveImage(w, *p->pic);
                if (cmd == 3) {
                    p->zoom = 1;
                    SetWindowPos(w, nullptr, 0, 0, p->pic->w, p->pic->h, SWP_NOMOVE | SWP_NOZORDER);
                    refresh(w);
                }
                if (cmd >= 4 && cmd <= 6)
                    SetLayeredWindowAttributes(w, 0, cmd == 4 ? 255 : cmd == 5 ? 191 : 115, LWA_ALPHA);
                if (cmd == 7)
                    DestroyWindow(w);
                return 0;
            }
            case WM_NCDESTROY:
                delete p;
                break;
            }
        } catch (...) {
            warn(L"贴图操作失败");
        }
        return DefWindowProc(w, m, k, l);
    }
};
void pin(Pic pic, int x, int y, Str original = {}) {
    auto p = make_unique<Pin>();
    p->pic = std::move(pic);
    p->originalText = std::move(original);
    HWND w = popup(Pin::proc, p.get(), WS_EX_LAYERED);
    SetLayeredWindowAttributes(w, 0, 255, LWA_ALPHA);
    place(w, rect(x, y, p->pic->w, p->pic->h));
    p.release();
    SetForegroundWindow(w);
}
void paste() {
    if (!OpenClipboard(mainWin))
        return;
    Pic pic;
    Str text;
    try {
        if (auto bmp = (HBITMAP)GetClipboardData(CF_BITMAP)) {
            BITMAP b{};
            GetObject(bmp, sizeof(b), &b);
            pic = make_unique<Image>(b.bmWidth, b.bmHeight);
            if (!GetDIBits(pic->dc, bmp, 0, pic->h, pic->bits, &pic->info, DIB_RGB_COLORS))
                pic.reset();
        } else if (auto mem = GetClipboardData(CF_UNICODETEXT)) {
            if (auto str = (wchar_t *)GlobalLock(mem)) {
                text = str;
                GlobalUnlock(mem);
            }
        }
    } catch (...) {
        CloseClipboard();
        throw;
    }
    CloseClipboard();
    if (!text.empty()) {
        pic = make_unique<Image>(
            520, clamp(60 + int(count(text.begin(), text.end(), L'\n') + text.size() / 27) * 26, 80, 1000));
        Draw d(pic->dc, rect(0, 0, pic->w, pic->h));
        d.fill(rect(0, 0, pic->w, pic->h), white);
        d.text(rect(14, 12, 490, pic->h - 24), text, 17, ink, false, true);
    }
    if (pic)
        pin(std::move(pic), 120, 120, text);
}
