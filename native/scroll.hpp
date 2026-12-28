#pragma once
#include "paint.hpp"
void complete();
HWND outline(RECT r) {
    auto w = popup(DefWindowProcW, nullptr, WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE);
    int a = width(r), b = height(r);
    HRGN rim = CreateRectRgn(0, 0, a + 4, b + 4), inner = CreateRectRgn(2, 2, a + 2, b + 2);
    CombineRgn(rim, rim, inner, RGN_DIFF);
    DeleteObject(inner);
    SetWindowRgn(w, rim, FALSE);
    SetLayeredWindowAttributes(w, 0, 255, LWA_ALPHA);
    SetWindowDisplayAffinity(w, 0x11);
    place(w, rect(r.left - 2, r.top - 2, a + 4, b + 4));
    HDC dc = GetDC(w);
    HBRUSH br = CreateSolidBrush(RGB(37, 93, 221));
    RECT area = client(w);
    FillRect(dc, &area, br);
    DeleteObject(br);
    ReleaseDC(w, dc);
    return w;
}

using Sample = vector<BYTE>;
Sample sample(Image &a) {
    GdiFlush();
    Sample out(128 * a.h);
    for (int y = 0; y < a.h; y++) {
        auto row = a.row(y);
        for (int i = 0; i < 128; i++) {
            int x = 2 + i * (a.w - 2 - min(18, a.w / 12)) / 128;
            unsigned rgb = row[x];
            out[y * 128 + i] = ((rgb & 255) + 2 * ((rgb >> 8) & 255) + ((rgb >> 16) & 255)) / 4;
        }
    }
    return out;
}
constexpr int miss = INT_MAX;
int shift(const Sample &a, const Sample &b) {
    if (a == b)
        return 0;
    int h = int(a.size() / 128), changes = 0;
    vector<int> votes(2 * h);
    for (int x = 0; x < 128; x += 16) {
        auto hash = [&](const Sample &s, int y) {
            unsigned code = 2166136261u;
            for (int j = 0; j < 4; j++)
                for (int i = x; i < x + 16; i++)
                    code = (code ^ s[(y + j) * 128 + i]) * 16777619;
            return code;
        };
        unordered_map<unsigned, int> pos;
        for (int y = 0; y < h - 3; y++) {
            auto p = pos.emplace(hash(a, y), y);
            if (!p.second)
                p.first->second = -1;
        }
        for (int y = 0; y < h - 3; y++) {
            auto p = pos.find(hash(b, y));
            if (p != pos.end() && p->second >= 0 && p->second != y)
                votes[h + p->second - y]++;
        }
    }
    for (size_t i = 0; i < a.size(); i++)
        changes += abs(a[i] - b[i]) >= 12;
    if (changes < 20)
        return 0;
    for (int n = 0; n < 8; n++) {
        int k = int(max_element(votes.begin(), votes.end()) - votes.begin());
        if (votes[k] < 6)
            break;
        votes[k] = 0;
        int dy = k - h, over = h - abs(dy), total = 0, ok = 0;
        if (over < max(48, h / 5))
            continue;
        for (int y = max(0, -dy) + over / 6; y < min(h, h - dy) - over / 6; y++)
            for (int x = 1; x < 128; x++) {
                int i = y * 128 + x;
                auto edge = [](const Sample &s, int i) { return abs(s[i] - s[i - 1]); };
                if (abs(edge(a, i) - edge(b, i)) < 12)
                    continue;
                total++;
                ok += abs(edge(a, i + dy * 128) - edge(b, i)) < 9;
            }
        if (total >= 20 && ok * 100 >= 68 * total)
            return dy;
    }
    return miss;
}

int limit() {
    ULONGLONG kb = 0;
    GetPhysicallyInstalledSystemMemory(&kb);
    auto gb = kb >> 20;
    return 1000000 * (gb >= 64 ? 300 : gb >= 32 ? 200 : gb >= 16 ? 100 : gb >= 8 ? 50 : 32);
}
struct Scroll {
    RECT area;
    HWND win{}, rim{};
    Pic last;
    Sample ref, tracked;
    vector<Pic> strips;
    int start = 0, h = 0, behind = 0, offset = 0;
    bool preview = false, fit = false;
    Str note;
    int w() { return last->w; }
    void append(Pic frame) {
        Sample data = sample(*frame);
        int dy = shift(ref, data);
        if (dy == miss && behind) {
            int delta = shift(tracked, data);
            if (delta != miss)
                dy = delta - behind;
        }
        if (dy == miss) {
            note = L"未接上，请慢慢回滚";
            return;
        }
        if (dy <= 0) {
            behind = -dy;
            tracked = std::move(data);
            note = behind ? L"已截过，请向下滚动" : L"请向下滚动";
            return;
        }
        if (h + dy > limit() / w()) {
            note = L"达到上限，请完成";
            return;
        }
        int seam = (last->h + dy) / 2;
        strips.push_back(last->crop(rect(0, start, w(), seam - start)));
        start = seam - dy;
        h += dy;
        behind = 0;
        last = std::move(frame);
        ref = std::move(data);
        note = L"已接上，继续向下滚动";
    }
    void read() {
        auto next = make_unique<Image>(w(), last->h);
        next->grab(area.left, area.top);
        append(std::move(next));
    }
    Pic compose() {
        auto a = make_unique<Image>(w(), h);
        int y = 0;
        for (auto &p : strips) {
            p->draw(a->dc, 0, y);
            y += p->h;
        }
        BitBlt(a->dc, 0, y, w(), last->h - start, last->dc, 0, start, SRCCOPY);
        return a;
    }
    void resume() {
        preview = false;
        rim = outline(area);
        place(win, nearBox(area, 440, 48));
        SetWindowDisplayAffinity(win, 0x11);
        SetTimer(win, 1, 92, nullptr);
        refresh(win);
    }
    void review() {
        KillTimer(win, 1);
        DestroyWindow(rim);
        rim = nullptr;
        preview = true;
        MONITORINFO m{sizeof(m)};
        GetMonitorInfo(MonitorFromRect(&area, MONITOR_DEFAULTTONEAREST), &m);
        auto r = m.rcWork;
        int a = min(width(r) - 40, clamp(w() + 40, 540, 1000)), b = min(height(r) - 64, 1000);
        place(win, rect(r.left + (width(r) - a) / 2, r.top + (height(r) - b) / 2, a, b));
        SetForegroundWindow(win);
        refresh(win);
    }
    void paint() {
        Paint p(win);
        RECT r = client(win);
        int a = width(r), b = height(r);
        if (!preview) {
            Draw d(p.dc, r);
            d.fill(r, white);
            d.text(rect(4, 0, 287, 48), to_wstring(h) + L" px    " + note, 13);
            d.button(rect(294, 6, 64, 36), L"取消");
            d.button(rect(364, 6, 70, 36), L"完成", true);
            return;
        }
        Image back(a, b);
        {
            Draw d(back.dc, r);
            d.fill(r, bg);
            d.fill(rect(0, 0, a, 52), white);
            d.text(rect(6, 0, 215, 52), L"长图预览    " + dimensions(w(), h), 15, ink, true);
            d.text(rect(221, 0, a - 350, 52), note, 12, sub);
            d.button(rect(a - 118, 8, 106, 36), fit ? L"适合宽度" : L"查看全图");
            d.fill(rect(0, b - 58, a, 58), white);
            d.button(rect(12, b - 47, 100, 36), L"继续截图");
            d.button(rect(a - 310, b - 47, 72, 36), L"取消");
            d.button(rect(a - 230, b - 47, 105, 36), L"保存 PNG");
            d.button(rect(a - 117, b - 47, 105, 36), L"复制长图", true);
        }
        int vh = b - 126;
        double scale = min(1., double(a - 40) / w());
        if (fit)
            scale = min(scale, double(vh) / h);
        offset = clamp(offset, 0, max(0, int(h * scale) - vh));
        IntersectClipRect(back.dc, 0, 60, a, 60 + vh);
        int y = 0;
        auto tile = [&](Image &im, int row) {
            int t = int(y * scale) - offset;
            y += im.h - row;
            int bot = int(y * scale) - offset;
            if (t >= vh || bot <= 0 || bot <= t)
                return;
            SetStretchBltMode(back.dc, HALFTONE);
            int ww = max(1, int(w() * scale));
            StretchBlt(back.dc, (a - ww) / 2, 60 + t, ww, bot - t, im.dc, 0, row, w(), im.h - row, SRCCOPY);
        };
        for (auto &piece : strips)
            tile(*piece, 0);
        tile(*last, start);
        SelectClipRgn(back.dc, nullptr);
        if (h * scale > vh) {
            int size = max(24, int(vh * vh / (h * scale)));
            auto thumb = rect(a - 9, 60 + int((vh - size) * offset / (h * scale - vh)), 5, size);
            FillRect(back.dc, &thumb, GetSysColorBrush(COLOR_SCROLLBAR));
        }
        back.draw(p.dc);
    }
    static LRESULT CALLBACK proc(HWND w, UINT m, WPARAM k, LPARAM l);
};
unique_ptr<Scroll> scroll;
LRESULT CALLBACK Scroll::proc(HWND w, UINT m, WPARAM k, LPARAM l) {
    if (!scroll)
        return DefWindowProc(w, m, k, l);
    auto &s = *scroll;
    auto close = [&] {
        if (s.rim)
            DestroyWindow(s.rim);
        DestroyWindow(w);
        scroll.reset();
        complete();
    };
    try {
        auto p = pt(l);
        RECT r = client(w);
        int a = width(r), b = height(r);
        if (m == WM_PAINT) {
            s.paint();
            return 0;
        }
        if (m == WM_CLOSE || (m == WM_KEYDOWN && k == VK_ESCAPE)) {
            close();
            return 0;
        }
        if (!s.preview) {
            if (m == WM_TIMER) {
                s.read();
                refresh(w);
            }
            if (m == WM_LBUTTONDOWN) {
                if (p.x >= 362) {
                    s.read();
                    s.review();
                } else if (p.x >= 290)
                    close();
            }
        } else {
            if (m == WM_MOUSEWHEEL) {
                s.offset -= GET_WHEEL_DELTA_WPARAM(k);
                refresh(w);
            }
            if ((m == WM_LBUTTONDOWN || (m == WM_MOUSEMOVE && (k & MK_LBUTTON))) && p.x >= a - 16 &&
                p.y >= 60 && p.y < b - 58) {
                s.offset = int(double(p.y - 60) / (b - 126) * s.h * min(1., double(a - 40) / s.w())) -
                           (b - 126) / 2;
                refresh(w);
            }
            bool save = false, copy = false;
            if (m == WM_LBUTTONDOWN) {
                if (p.y < 52 && p.x > a - 120) {
                    s.fit = !s.fit;
                    refresh(w);
                } else if (p.y < 52)
                    SendMessage(w, WM_NCLBUTTONDOWN, HTCAPTION, 0);
                else if (p.y > b - 58) {
                    if (p.x < 120)
                        s.resume();
                    else if (p.x > a - 120)
                        copy = true;
                    else if (p.x > a - 235)
                        save = true;
                    else if (p.x > a - 314)
                        close();
                }
            }
            if (m == WM_KEYDOWN && GetKeyState(VK_CONTROL) < 0) {
                copy = k == 'C';
                save = k == 'S';
            }
            if (copy || save) {
                auto im = s.compose();
                if (copy ? copyImage(w, *im) : saveImage(w, *im))
                    close();
            }
        }
    } catch (...) {
        KillTimer(w, 1);
        warn(L"长图处理失败，请检查可用内存。");
    }
    return DefWindowProc(w, m, k, l);
}
void beginScroll(RECT r, Pic first) {
    scroll = make_unique<Scroll>();
    auto &s = *scroll;
    s.area = r;
    s.h = first->h;
    s.ref = sample(*first);
    s.last = std::move(first);
    s.note = L"请向下滚动";
    s.win = popup(Scroll::proc);
    s.resume();
}
