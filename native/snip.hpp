#pragma once
#include "scroll.hpp"
#include <commctrl.h>
void beginRecord(RECT r);
enum Tool {
    Move,
    Box,
    Oval,
    Arrow,
    Pen,
    Highlight,
    Mosaic,
    Text,
    LongShot,
    Undo,
    Stick,
    Save,
    Cancel,
    Copy
};
struct Stroke {
    Tool tool;
    Pixel color;
    vector<POINT> points;
    Str text;
};
void mosaic(Image &im, POINT p) {
    for (int y = (p.y / 12 - 1) * 12; y <= (p.y / 12 + 1) * 12; y += 12)
        for (int x = (p.x / 12 - 1) * 12; x <= (p.x / 12 + 1) * 12; x += 12) {
            if (x < 0 || y < 0 || x >= im.w || y >= im.h)
                continue;
            int a = min(x + 12, im.w), b = min(y + 12, im.h);
            unsigned r = 0, g = 0, blue = 0, n = (a - x) * (b - y);
            for (int j = y; j < b; j++)
                for (int i = x; i < a; i++) {
                    Pixel col = im.row(j)[i];
                    r += (col >> 16) & 255;
                    g += (col >> 8) & 255;
                    blue += col & 255;
                }
            for (int j = y; j < b; j++)
                fill(im.row(j) + x, im.row(j) + a, (r / n << 16) | (g / n << 8) | (blue / n));
        }
}
void raster(Draw &d, Image &src) {
    ComPtr<ID2D1Bitmap> bmp;
    GdiFlush();
    check(d.rt->CreateBitmap(
        D2D1::SizeU(src.w, src.h), src.bits, src.w * 4,
        D2D1::BitmapProperties(D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_IGNORE)),
        &bmp));
    d.rt->DrawBitmap(bmp.Get());
}
void drawStroke(Image &im, Stroke &s, POINT origin) {
    auto local = [&](POINT p) { return POINT{p.x - origin.x, p.y - origin.y}; };
    POINT a = local(s.points.front()), b = local(s.points.back());
    auto r = sorted(a, b);
    if (s.tool == Mosaic) {
        GdiFlush();
        mosaic(im, a);
        for (auto pt : s.points) {
            auto q = local(pt);
            int count = max(1, int(hypot(q.x - a.x, q.y - a.y) / 6));
            for (int j = 1; j <= count; j++)
                mosaic(im, {a.x + (q.x - a.x) * j / count, a.y + (q.y - a.y) * j / count});
            a = q;
        }
        return;
    }
    Draw d(im.dc, rect(0, 0, im.w, im.h));
    raster(d, im);
    auto c = s.color;
    if (s.tool == Box)
        d.rt->DrawRectangle(d.box(r), d.color(c), 3);
    if (s.tool == Oval)
        d.rt->DrawEllipse(
            D2D1::Ellipse({(a.x + b.x) / 2.f, (a.y + b.y) / 2.f}, width(r) / 2.f, height(r) / 2.f),
            d.color(c), 3);
    if (s.tool == Arrow) {
        d.line(a.x, a.y, b.x, b.y, c, 3);
        auto angle = atan2(b.y - a.y, b.x - a.x);
        for (auto t : {angle + .48, angle - .48})
            d.line(b.x, b.y, b.x - 16 * cos(t), b.y - 16 * sin(t), c, 3);
    }
    if (s.tool == Text)
        d.text({a.x, a.y, im.w, im.h}, s.text, 19, c, true, true);
    if (s.tool == Pen || s.tool == Highlight) {
        for (auto p : s.points) {
            auto q = local(p);
            bool hi = s.tool == Highlight;
            d.line(a.x, a.y, q.x, q.y, c, hi ? 15 : 3, hi ? .36f : 1.f);
            a = q;
        }
    }
}
struct Snip {
    HWND win{}, edit{};
    HFONT font{};
    HBRUSH editBg{};
    RECT screen = desktop(), box{}, old{}, bar{};
    POINT start{}, pos{};
    int mode = 1, edge = 0;
    bool selected = false, drag = false, marked = false;
    Tool tool = Move;
    Pixel colors[6] = {0xf34455, 0xf7b417, 0x12b783, 0x3386ff, 0x252c39, white};
    int color = 0, hover = -1;
    Pic src, part, base;
    vector<Stroke> strokes;
    vector<RECT> windows;
    ~Snip() {
        if (editBg)
            DeleteObject(editBg);
        if (font)
            DeleteObject(font);
    }
    void rebuild() {
        part = src->crop(box);
        for (auto &s : strokes)
            drawStroke(*part, s, {box.left, box.top});
    }
    RECT absolute() {
        auto a = box;
        OffsetRect(&a, screen.left, screen.top);
        return a;
    }
    void layout() {
        bar = nearBox(absolute(), 14 * 40 + 6 * 22 + 12, 48);
        OffsetRect(&bar, -screen.left, -screen.top);
    }
    RECT loupe(POINT at) const {
        return rect(at.x + 135 < src->w ? at.x + 18 : at.x - 125,
                    at.y + 150 < src->h ? at.y + 18 : at.y - 140, 108, 128);
    }
    void paint() {
        Paint p(win);
        auto r = client(win);
        // The loupe moves on almost every mouse event. Only upload the damaged
        // rectangle; do not rebuild a full virtual desktop for a 108 px magnifier.
        auto area = p.ps.rcPaint;
        if (IsRectEmpty(&area))
            return;
        Draw d(p.dc, area);
        if (EqualRect(&area, &r))
            raster(d, *src);
        else {
            auto clip = src->crop(area);
            raster(d, *clip);
            d.rt->SetTransform(D2D1::Matrix3x2F::Translation(-area.left, -area.top));
        }
        if (selected || marked) {
            auto shade = [&](RECT a) { d.fill(a, 0x101828, 0, .46f); };
            shade({0, 0, r.right, box.top});
            shade({0, box.bottom, r.right, r.bottom});
            shade({0, box.top, box.left, box.bottom});
            shade({box.right, box.top, r.right, box.bottom});
        }
        RECT intersection{};
        if (selected && part && (!drag || tool != Move) && IntersectRect(&intersection, &box, &area)) {
            d.rt->SetTransform(
                D2D1::Matrix3x2F::Translation(intersection.left - area.left, intersection.top - area.top));
            if (EqualRect(&box, &intersection))
                raster(d, *part);
            else {
                OffsetRect(&intersection, -box.left, -box.top);
                auto visible = part->crop(intersection);
                raster(d, *visible);
            }
            d.rt->SetTransform(D2D1::Matrix3x2F::Translation(-area.left, -area.top));
        }
        if (width(box) > 0) {
            d.rt->DrawRectangle(d.box(box), d.color(blue), 2);
            auto label = rect(clamp(int(box.left), 0, max(0, src->w - 124)),
                              box.top > 36 ? box.top - 33 : box.top + 5, 124, 26);
            d.fill(label, ink, 6);
            d.text(label, dimensions(width(box), height(box)), 13, white);
        }
        if (!selected && !drag && mode != 3 && pos.x >= 0 && pos.y >= 0 && pos.x < src->w &&
            pos.y < src->h) {
            auto bounds = loupe(pos);
            int lx = bounds.left, ly = bounds.top;
            d.fill(rect(lx, ly, 108, 128), ink, 8);
            for (int y = -6; y <= 6; y++)
                for (int x = -6; x <= 6; x++)
                    d.fill(rect(lx + 50 + x * 8, ly + 50 + y * 8, 8, 8),
                           src->row(
                               clamp(int(pos.y + y), 0, src->h - 1))[clamp(int(pos.x + x), 0, src->w - 1)]);
            d.rt->DrawRectangle(d.box(rect(lx + 50, ly + 50, 8, 8)), d.color(blue), 2);
            d.text(rect(lx, ly + 106, 108, 21), hexColor(), 13, white);
        }
        if (!selected || drag)
            return;
        if (tool == Move)
            for (int i = 0; i < 9; i++)
                if (i != 4) {
                    int x = box.left + width(box) * (i % 3) / 2, y = box.top + height(box) * (i / 3) / 2;
                    d.fill(rect(x - 4, y - 4, 8, 8), blue, 4);
                    d.fill(rect(x - 2, y - 2, 4, 4), white, 2);
                }
        d.fill(bar, white, 10);
        d.rt->DrawRoundedRectangle({d.box(bar), 10, 10}, d.color(0xcbd6e5));
        const wchar_t *names[] = {L"选区", L"矩形", L"椭圆", L"箭头", L"画笔", L"荧光", L"马赛克",
                                  L"文字", L"长图", L"撤销", L"贴图", L"保存", L"取消", L"复制"};
        for (int i = 0; i < 14; i++) {
            auto b = rect(bar.left + 6 + i * 40, bar.top + 6, 38, 36);
            if (tool == i || i == Copy || hover == i)
                d.fill(b, i == Copy ? blue : tool == i ? ice : bg, 7);
            Pixel c = tool == i || hover == i ? blue : ink;
            int x = b.left + 19, y = b.top + 18;
            auto stroke = [&](int a, int v, int t, int z) { d.line(x + a, y + v, x + t, y + z, c); };
            auto outline = [&](int x0, int y0, int a, int v) {
                d.rt->DrawRectangle(d.box(rect(x + x0, y + y0, a, v)), d.color(c), 1.8f);
            };
            switch (i) {
            case Move:
                stroke(-7, -8, 7, 0);
                stroke(7, 0, 0, 2);
                stroke(0, 2, -3, 8);
                stroke(-3, 8, -7, -8);
                break;
            case Box:
                outline(-8, -7, 16, 14);
                break;
            case Oval:
                d.rt->DrawEllipse(D2D1::Ellipse({float(x), float(y)}, 8, 8), d.color(c), 2);
                break;
            case Arrow:
                stroke(-7, 7, 7, -7);
                stroke(7, -7, 7, 2);
                stroke(7, -7, -2, -7);
                break;
            case Pen:
            case Highlight:
                stroke(-7, 2, 3, -8);
                stroke(3, -8, 8, -3);
                stroke(8, -3, -2, 7);
                stroke(-7, 2, -7, 7);
                stroke(-7, 7, -2, 7);
                stroke(-7, 2, -2, 7);
                if (i == Highlight)
                    d.fill(rect(x - 8, y + 8, 18, 3), colors[color], 1);
                break;
            case Mosaic:
                for (int j = 0; j < 9; j++)
                    d.fill(rect(x - 8 + j % 3 * 6, y - 8 + j / 3 * 6, 5, 5), j % 2 ? 0xb1bed1 : c, 1);
                break;
            case Text:
                stroke(-8, -7, 8, -7);
                stroke(0, -7, 0, 8);
                stroke(-4, 8, 4, 8);
                break;
            case Undo:
                stroke(-8, -4, 5, -4);
                stroke(-8, -4, -3, 1);
                stroke(-8, -4, -3, -9);
                stroke(5, -4, 8, 0);
                stroke(8, 0, 8, 4);
                stroke(8, 4, 4, 7);
                stroke(4, 7, -4, 7);
                break;
            case Save:
                stroke(0, -9, 0, 3);
                stroke(0, 3, -5, -2);
                stroke(0, 3, 5, -2);
                stroke(-8, 3, -8, 8);
                stroke(-8, 8, 8, 8);
                stroke(8, 8, 8, 3);
                break;
            case Cancel:
                stroke(-6, -6, 6, 6);
                stroke(-6, 6, 6, -6);
                break;
            default:
                d.text(b, names[i], 13, i == Copy ? white : c, true);
                break;
            }
        }
        if (hover >= 0) {
            auto tip = rect(bar.left + hover * 40, bar.top > 40 ? bar.top - 33 : bar.bottom + 6, 58, 26);
            d.fill(tip, ink, 6);
            d.text(tip, names[hover], 13, white);
        }
        for (int i = 0; i < 6; i++) {
            int x = bar.left + 6 + 560 + i * 22, y = bar.top + 14;
            d.fill(rect(x, y, 20, 20), i == color ? blue : 0xd7dfec, 10);
            d.fill(rect(x + 2, y + 2, 16, 16), colors[i], 8);
        }
    }
    Str hexColor() {
        wchar_t s[10];
        swprintf_s(s, 10, L"#%06X",
                   src->row(clamp(int(pos.y), 0, src->h - 1))[clamp(int(pos.x), 0, src->w - 1)] & 0xffffff);
        return s;
    }
    static LRESULT CALLBACK editProc(HWND e, UINT msg, WPARAM k, LPARAM l, UINT_PTR, DWORD_PTR ptr) {
        if (msg == WM_KEYDOWN && (k == VK_ESCAPE || (k == VK_RETURN && GetKeyState(VK_SHIFT) >= 0))) {
            PostMessage(GetParent(e), WM_APP + 10, k, 0);
            return 0;
        }
        if (msg == WM_CHAR && k == VK_RETURN && GetKeyState(VK_SHIFT) >= 0)
            return 0;
        return DefSubclassProc(e, msg, k, l);
    }
    void finishText(bool keep = true) {
        if (!edit)
            return;
        Str txt(GetWindowTextLength(edit) + 1, 0);
        GetWindowText(edit, txt.data(), int(txt.size()));
        txt.pop_back();
        DestroyWindow(edit);
        edit = nullptr;
        DeleteObject(editBg);
        editBg = nullptr;
        SetFocus(win);
        if (keep && !txt.empty()) {
            strokes.push_back({Text, colors[color], {start}, txt});
            rebuild();
        }
        refresh(win);
    }
    void press() {
        finishText();
        start = pos;
        if (selected && PtInRect(&bar, pos)) {
            int x = clamp(int(pos.x - bar.left - 6), 0, 691);
            if (x >= 560)
                color = (x - 560) / 22;
            else {
                action(Tool(x / 40));
                return;
            }
            refresh(win);
            return;
        }
        if (selected) {
            if (tool == Move) {
                edge = (abs(pos.x - box.left) <= 7    ? 1
                        : abs(pos.x - box.right) <= 7 ? 2
                                                      : 0) |
                       (abs(pos.y - box.top) <= 7      ? 4
                        : abs(pos.y - box.bottom) <= 7 ? 8
                                                       : 0);
                old = box;
                if (!edge && !PtInRect(&box, pos))
                    return;
            } else if (!PtInRect(&box, pos))
                return;
            else if (tool == Text) {
                start.x = max(box.left, min(pos.x, box.right - 140));
                start.y = max(box.top, min(pos.y, box.bottom - 38));
                auto back =
                    part->crop(rect(start.x - box.left, start.y - box.top, min(380L, box.right - start.x),
                                    min(86L, box.bottom - start.y)));
                editBg = CreatePatternBrush(back->bmp);
                edit = CreateWindowEx(0, L"EDIT", L"",
                                      WS_CHILD | WS_VISIBLE | WS_BORDER | ES_MULTILINE | ES_WANTRETURN |
                                          ES_AUTOVSCROLL,
                                      start.x, start.y, min(380L, box.right - start.x),
                                      min(86L, box.bottom - start.y), win, nullptr, instance, nullptr);
                if (!font)
                    font = CreateFont(-19, 0, 0, 0, 700, 0, 0, 0, DEFAULT_CHARSET, 0, 0, 0, 0,
                                      L"Microsoft YaHei UI");
                SendMessage(edit, WM_SETFONT, (WPARAM)font, TRUE);
                SetWindowSubclass(edit, editProc, 1, (DWORD_PTR)this);
                SetFocus(edit);
                return;
            } else {
                if (tool != Mosaic)
                    base = std::move(part);
                strokes.push_back({tool, colors[color], {pos}, {}});
            }
        }
        drag = true;
        SetCapture(win);
    }
    void motion(POINT previous = {}) {
        pos.x = clamp(pos.x, 0L, LONG(src->w));
        pos.y = clamp(pos.y, 0L, LONG(src->h));
        if (!drag) {
            if (selected) {
                int next = PtInRect(&bar, pos) ? int(pos.x - bar.left - 6) / 40 : -1;
                if (next >= 14)
                    next = -1;
                if (hover != next) {
                    hover = next;
                    auto area = bar;
                    InflateRect(&area, 2, 36);
                    InvalidateRect(win, &area, FALSE);
                }
                return;
            }
            auto prior = box;
            box = {};
            for (auto r : windows)
                if (PtInRect(&r, pos)) {
                    box = r;
                    break;
                }
            if (EqualRect(&prior, &box)) {
                if (mode != 3) {
                    auto last = loupe(previous), next = loupe(pos);
                    InvalidateRect(win, &last, FALSE);
                    InvalidateRect(win, &next, FALSE);
                }
                return;
            }
        } else if (!selected) {
            if (marked || abs(pos.x - start.x) > 4 || abs(pos.y - start.y) > 4) {
                marked = true;
                box = sorted(pos, start);
            }
        } else if (tool == Move) {
            box = old;
            if (!edge)
                OffsetRect(&box, clamp(pos.x - start.x, -old.left, src->w - old.right),
                           clamp(pos.y - start.y, -old.top, src->h - old.bottom));
            if (edge & 1)
                box.left = min(pos.x, old.right - 10);
            if (edge & 2)
                box.right = max(pos.x, old.left + 10);
            if (edge & 4)
                box.top = min(pos.y, old.bottom - 10);
            if (edge & 8)
                box.bottom = max(pos.y, old.top + 10);
        } else {
            POINT q{clamp(pos.x, box.left, box.right - 1), clamp(pos.y, box.top, box.bottom - 1)};
            strokes.back().points.push_back(q);
            if (tool == Mosaic) {
                auto &pts = strokes.back().points;
                Stroke segment{Mosaic, 0, {pts[pts.size() - 2], q}, {}};
                drawStroke(*part, segment, {box.left, box.top});
            } else {
                part = base->crop(rect(0, 0, base->w, base->h));
                drawStroke(*part, strokes.back(), {box.left, box.top});
            }
        }
        refresh(win);
    }
    void release();
    void action(Tool cmd);
    static LRESULT CALLBACK proc(HWND w, UINT msg, WPARAM k, LPARAM l);
};
unique_ptr<Snip> snip;
void endSnip() {
    DestroyWindow(snip->win);
    snip.reset();
}
void Snip::action(Tool cmd) {
    if (drag)
        return;
    finishText();
    if (cmd == Cancel) {
        endSnip();
        complete();
        return;
    }
    if (!selected)
        return;
    if (cmd <= Text)
        tool = cmd;
    else if (cmd == Undo) {
        if (!strokes.empty())
            strokes.pop_back();
        rebuild();
    } else if (cmd == LongShot) {
        if (width(box) < 80 || height(box) < 120) {
            warn(L"请框选至少 80 × 120 的区域");
            return;
        }
        if (!strokes.empty() &&
            MessageBox(win, L"长图将从未标注的原图开始，继续吗？", L"SnipCast", MB_YESNO) != IDYES)
            return;
        auto r = absolute();
        auto first = src->crop(box);
        endSnip();
        DwmFlush();
        beginScroll(r, std::move(first));
        return;
    } else {
        if (cmd == Copy && !copyImage(win, *part)) {
            warn(L"剪贴板忙，请重试");
            return;
        }
        if (cmd == Save && !saveImage(win, *part))
            return;
        if (cmd == Stick)
            pin(std::move(part), absolute().left, absolute().top);
        endSnip();
        complete();
        return;
    }
    refresh(win);
}
void Snip::release() {
    if (!drag)
        return;
    motion();
    drag = false;
    base.reset();
    ReleaseCapture();
    if (width(box) < 10 || height(box) < 10) {
        marked = false;
        return;
    }
    if (mode == 3) {
        auto r = absolute();
        endSnip();
        DwmFlush();
        beginRecord(r);
        return;
    }
    bool redraw = !selected || tool == Move;
    selected = true;
    layout();
    if (mode == 4) {
        mode = 1;
        rebuild();
        action(LongShot);
        return;
    }
    if (redraw)
        rebuild();
    refresh(win);
}
LRESULT CALLBACK Snip::proc(HWND w, UINT msg, WPARAM k, LPARAM l) {
    if (!snip)
        return DefWindowProc(w, msg, k, l);
    auto &s = *snip;
    try {
        switch (msg) {
        case WM_PAINT:
            s.paint();
            return 0;
        case WM_CAPTURECHANGED:
            if (s.drag) {
                if (s.selected && s.tool != Move)
                    s.strokes.pop_back();
                s.base.reset();
                s.drag = false;
                if (s.selected)
                    s.rebuild();
                refresh(w);
            }
            return 0;
        case WM_CTLCOLOREDIT: {
            auto dc = (HDC)k;
            auto col = s.colors[s.color];
            SetTextColor(dc, RGB(col >> 16, (col >> 8) & 255, col & 255));
            SetBkMode(dc, TRANSPARENT);
            return (LRESULT)s.editBg;
        }
        case WM_SETCURSOR:
            SetCursor(LoadCursor(nullptr, s.selected && PtInRect(&s.bar, s.pos) ? IDC_HAND
                                          : s.selected && s.tool == Text        ? IDC_IBEAM
                                          : s.selected && s.tool == Move        ? IDC_SIZEALL
                                                                                : IDC_CROSS));
            return TRUE;
        case WM_MOUSEMOVE: {
            auto prev = s.pos;
            s.pos = pt(l);
            s.motion(prev);
            return 0;
        }
        case WM_LBUTTONDOWN:
            s.pos = pt(l);
            s.press();
            return 0;
        case WM_LBUTTONUP:
            s.pos = pt(l);
            s.release();
            return 0;
        case WM_LBUTTONDBLCLK:
            if (s.selected && s.tool == Move && !PtInRect(&s.bar, pt(l)))
                s.action(Copy);
            else
                s.press();
            return 0;
        case WM_APP + 10:
            s.finishText(k != VK_ESCAPE);
            return 0;
        case WM_CLOSE:
        case WM_RBUTTONDOWN:
        case WM_KEYDOWN:
            if (msg != WM_KEYDOWN || k == VK_ESCAPE) {
                if (s.edit)
                    s.finishText(false);
                else {
                    endSnip();
                    complete();
                }
            } else if (k == 'C' && !s.selected) {
                auto str = s.hexColor();
                if (clipboard(w, CF_UNICODETEXT, str.c_str(), (str.size() + 1) * 2)) {
                    endSnip();
                    complete();
                }
            } else if (GetKeyState(VK_CONTROL) < 0) {
                if (k == 'Z')
                    s.action(Undo);
                else if (k == 'C')
                    s.action(Copy);
                else if (k == 'S')
                    s.action(Save);
            }
            return 0;
        }
    } catch (...) {
        if (snip)
            endSnip();
        complete();
        warn(L"截图操作失败，请缩小选区或重试。");
    }
    return DefWindowProc(w, msg, k, l);
}
void capture(int mode) {
    auto obj = make_unique<Snip>();
    auto &s = *obj;
    s.mode = mode;
    auto r = s.screen;
    s.src = make_unique<Image>(width(r), height(r));
    s.src->grab(r.left, r.top);
    s.win = popup(Snip::proc, nullptr, 0, WS_POPUP | WS_CLIPCHILDREN);
    GetCursorPos(&s.pos);
    s.pos.x -= r.left;
    s.pos.y -= r.top;
    snip = std::move(obj);
    place(s.win, r);
    // Present the frozen desktop before window discovery and DirectWrite initialization.
    HDC dc = GetDC(s.win);
    s.src->draw(dc);
    ReleaseDC(s.win, dc);
    GdiFlush();
    SetForegroundWindow(s.win);
    SetFocus(s.win);
    EnumWindows(
        [](HWND w, LPARAM l) -> BOOL {
            auto &s = *(Snip *)l;
            RECT a{}, clip{};
            DWORD hidden = 0;
            if (!IsWindowVisible(w) || IsIconic(w) || !GetWindowTextLength(w) ||
                (GetWindowLong(w, GWL_EXSTYLE) & WS_EX_TOOLWINDOW))
                return TRUE;
            DwmGetWindowAttribute(w, DWMWA_CLOAKED, &hidden, sizeof(hidden));
            if (hidden)
                return TRUE;
            if (FAILED(DwmGetWindowAttribute(w, DWMWA_EXTENDED_FRAME_BOUNDS, &a, sizeof(a))))
                GetWindowRect(w, &a);
            if (IntersectRect(&clip, &a, &s.screen) && width(clip) > 24 && height(clip) > 24) {
                OffsetRect(&clip, -s.screen.left, -s.screen.top);
                s.windows.push_back(clip);
            }
            return TRUE;
        },
        (LPARAM)&s);
    s.motion();
    refresh(s.win);
    UpdateWindow(s.win);
}
