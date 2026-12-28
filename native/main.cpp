#include "record.hpp"
#include "snip.hpp"

constexpr UINT trayEvent = WM_APP + 1;
constexpr wchar_t runKey[] = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
unique_ptr<Recording> rec;
NOTIFYICONDATA tray{sizeof(tray)};
HWND controls{}, frameBorder{};
bool restore = false, exiting = false, autoRun = false;
UINT restarted;
void startup(bool change) {
    wchar_t path[32768], value[32768];
    GetModuleFileName(nullptr, path, 32768);
    Str cmd = L"\"" + Str(path) + L"\"";
    DWORD n = sizeof(value);
    auto read = [&] {
        return RegGetValue(HKEY_CURRENT_USER, runKey, L"SnipCast", RRF_RT_REG_SZ, nullptr, value, &n) ==
               ERROR_SUCCESS;
    };
    bool exists = read();
    if (change) {
        if (exists && cmd != value &&
            MessageBox(mainWin, L"自启项目前指向另一版本。改用当前版本吗？", L"SnipCast", MB_YESNO) !=
                IDYES)
            return;
        LONG err = exists && cmd == value
                       ? RegDeleteKeyValue(HKEY_CURRENT_USER, runKey, L"SnipCast")
                       : RegSetKeyValue(HKEY_CURRENT_USER, runKey, L"SnipCast", REG_SZ, cmd.c_str(),
                                        DWORD((cmd.size() + 1) * sizeof(wchar_t)));
        if (err != ERROR_SUCCESS)
            warn(L"无法更新自启设置");
        n = sizeof(value);
        exists = read();
    }
    autoRun = exists && cmd == value;
    refresh(mainWin);
}
void complete() {
    fonts.Reset();
    factory.Reset();
    if (restore) {
        ShowWindow(mainWin, SW_SHOW);
        SetForegroundWindow(mainWin);
    }
    restore = false;
}
void stop(bool cancel) {
    if (!rec)
        return;
    if (cancel)
        rec->cancel = true;
    SetEvent(rec->stop);
    if (controls) {
        DestroyWindow(controls);
        controls = nullptr;
    }
    if (frameBorder) {
        DestroyWindow(frameBorder);
        frameBorder = nullptr;
    }
    say(L"正在保存…");
}
LRESULT CALLBACK controlProc(HWND w, UINT m, WPARAM k, LPARAM l) {
    if (!rec)
        return DefWindowProc(w, m, k, l);
    if (m == WM_TIMER)
        refresh(w);
    if (m == WM_PAINT) {
        Paint p(w);
        Draw d(p.dc, client(w));
        d.fill(client(w), white);
        auto time = (GetTickCount64() - rec->start) / 1000;
        wchar_t buf[100];
        swprintf_s(buf, 100, L"%02u:%02u    %d × %d   %s", unsigned(time / 60), unsigned(time % 60),
                   width(rec->area), height(rec->area), rec->gif ? L"GIF" : L"MP4");
        d.fill(rect(12, 18, 10, 10), 0xed354b, 5);
        d.text(rect(25, 0, 215, 46), buf, 13, ink, true);
        d.button(rect(245, 6, 64, 34), L"取消");
        d.button(rect(315, 6, 68, 34), L"停止", true);
        return 0;
    }
    if (m == WM_LBUTTONDOWN) {
        int x = pt(l).x;
        if (x >= 245)
            stop(x < 312);
        else
            SendMessage(w, WM_NCLBUTTONDOWN, HTCAPTION, 0);
        return 0;
    }
    if (m == WM_CLOSE) {
        stop(false);
        return 0;
    }
    return DefWindowProc(w, m, k, l);
}
void beginRecord(RECT r) {
    r.right -= width(r) % 2;
    r.bottom -= height(r) % 2;
    if (width(r) < 16 || height(r) < 16) {
        complete();
        warn(L"录制范围过小");
        return;
    }
    auto obj = make_unique<Recording>();
    obj->owner = mainWin;
    obj->area = r;
    obj->mouse = mouse;
    obj->gif = gif;
    obj->fps = fps;
    SHCreateDirectoryEx(nullptr, folder.c_str(), nullptr);
    obj->path = folder + L"\\REC_" + stamp() + (gif ? L".gif" : L".mp4");
    controls = popup(controlProc);
    if (border)
        frameBorder = outline(r);
    SetWindowDisplayAffinity(controls, 0x11);
    place(controls, nearBox(r, 390, 46));
    try {
        obj->begin();
    } catch (...) {
        DestroyWindow(controls);
        if (frameBorder)
            DestroyWindow(frameBorder);
        throw;
    }
    rec = std::move(obj);
    SetTimer(controls, 1, 500, nullptr);
    refresh(controls);
}
void onRecorded() {
    WaitForSingleObject(rec->thread, INFINITE);
    stop(rec->cancel);
    fonts.Reset();
    factory.Reset();
    if (rec->cancel || FAILED(rec->error)) {
        if (rec->cancel)
            DeleteFile(rec->path.c_str());
        say(rec->cancel ? L"已取消录制" : L"录制失败");
        if (!rec->cancel) {
            wchar_t str[156];
            swprintf_s(str, 156, L"无法完成录制 (0x%08X)。请检查保存目录、区域大小和系统媒体组件。",
                       unsigned(rec->error));
            warn(str);
        }
    } else {
        lastFile = rec->path;
        say(L"录制完成，点击「最近录制」查看");
    }
    rec.reset();
    complete();
    if (exiting)
        DestroyWindow(mainWin);
}
void quit() {
    if (rec) {
        if (MessageBox(mainWin, L"保存当前录制并退出？", L"SnipCast", MB_YESNO) == IDYES) {
            exiting = true;
            stop(false);
        }
        return;
    }
    DestroyWindow(mainWin);
}
void launch(int id) {
    if (id == 2) {
        if (snip)
            snip->action(Stick);
        else
            paste();
        return;
    }
    if (rec) {
        if (id == 3)
            stop(false);
        return;
    }
    if (snip || scroll)
        return;
    restore = IsWindowVisible(mainWin);
    if (restore) {
        ShowWindow(mainWin, SW_HIDE);
        DwmFlush();
    }
    if (id == 5)
        beginRecord(desktop());
    else
        capture(id);
}
void show() {
    startup(false);
    ShowWindow(mainWin, SW_RESTORE);
    SetForegroundWindow(mainWin);
}
void openFolder() {
    SHCreateDirectoryEx(nullptr, folder.c_str(), nullptr);
    ShellExecute(nullptr, L"open", folder.c_str(), nullptr, nullptr, SW_SHOW);
}
void menu() {
    HMENU m = CreatePopupMenu();
    AppendMenu(m, 0, 10, L"打开主面板");
    AppendMenu(m, 0, 1, L"区域截图\tF1");
    AppendMenu(m, 0, 4, L"滚动截图\tShift + F1");
    AppendMenu(m, 0, 2, L"剪贴板贴图\tF3");
    AppendMenu(m, 0, 3, rec ? L"停止录屏\tF9" : L"区域录屏\tF9");
    AppendMenu(m, MF_SEPARATOR, 0, nullptr);
    AppendMenu(m, 0, 11, L"打开保存目录");
    AppendMenu(m, autoRun ? MF_CHECKED : 0, 12, L"开机自启");
    AppendMenu(m, 0, 13, L"完全退出");
    POINT p;
    GetCursorPos(&p);
    SetForegroundWindow(mainWin);
    int id = TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON, p.x, p.y, 0, mainWin, nullptr);
    DestroyMenu(m);
    PostMessage(mainWin, WM_NULL, 0, 0);
    if (id == 10)
        show();
    else if (id == 11)
        openFolder();
    else if (id == 12)
        startup(true);
    else if (id == 13)
        quit();
    else if (id)
        launch(id);
}
void panel(HWND w) {
    Paint p(w);
    Draw d(p.dc, client(w));
    d.fill(client(w), bg);
    d.text(rect(12, 12, 145, 44), L"SnipCast", 24, ink, true);
    auto toggle = [&](int x, int y, Str s, bool on, int gap) {
        d.text(rect(x, y, gap, 34), s, 14);
        d.fill(rect(x + gap + 4, y + 7, 36, 20), on ? blue : 0xa9b5c9, 10);
        d.fill(rect(x + gap + (on ? 23 : 7), y + 10, 14, 14), white, 7);
    };
    toggle(181, 17, L"开机自启", autoRun, 70);
    d.text(rect(310, 17, 60, 34), L"帮助", 14, sub);
    d.text(rect(380, 17, 95, 34), L"隐藏到托盘", 14, blue);
    const wchar_t *actions[] = {L"区域截图     F1", L"剪贴板贴图   F3", L"框选录屏     F9", L"全屏录屏"};
    for (int i = 0; i < 4; i++)
        d.button(rect(20 + i % 2 * 235, 70 + i / 2 * 68, 225, 58), actions[i], i == 0, white);
    d.button(rect(20, 206, 460, 50), L"滚动截图          向下滚动拼接长图          Shift + F1", false, ice);
    d.text(rect(20, 264, 80, 40), L"录屏设置", 16, ink, true);
    d.text(rect(360, 264, 120, 40), L"打开目录", 14, blue);
    d.fill(rect(20, 308, 460, 205), white, 14);
    d.text(rect(28, 322, 75, 36), L"帧率");
    d.text(rect(28, 366, 75, 36), L"格式");
    d.button(rect(110, 322, 170, 36), L"30 FPS", fps == 30);
    d.button(rect(288, 322, 170, 36), L"60 FPS", fps == 60);
    d.button(rect(110, 366, 170, 36), L"MP4 · H.264", !gif);
    d.button(rect(288, 366, 170, 36), L"GIF", gif);
    toggle(32, 414, L"录制鼠标指针", mouse, 128);
    toggle(260, 414, L"显示录制边框", border, 128);
    d.text(rect(35, 463, 355, 34), folder, 13, sub);
    d.text(rect(396, 463, 68, 34), L"更改", 14, blue);
    d.text(rect(16, 526, 345, 36), status, 13, sub);
    d.text(rect(365, 526, 110, 36), L"最近录制", 14, lastFile.empty() ? sub : blue);
}
void click(POINT p) {
    int x = p.x, y = p.y;
    if (y < 60) {
        if (x > 380)
            ShowWindow(mainWin, SW_HIDE);
        else if (x > 310)
            MessageBox(mainWin,
                       L"F1 截图    Shift + F1 滚动截图    F3 贴图    F9 录屏或停止\nCtrl+C 复制    Ctrl+S "
                       L"保存    Ctrl+Z 撤销    C 取色\n双击关闭贴图，滚轮缩放，右键调整透明度。",
                       L"快捷操作", MB_OK);
        else if (x > 180)
            startup(true);
    } else if (y >= 70 && y < 206)
        launch(y < 136 ? (x < 250 ? 1 : 2) : (x < 250 ? 3 : 5));
    else if (y >= 206 && y < 256)
        launch(4);
    else if (y >= 264 && y < 308 && x > 350)
        openFolder();
    else if (y >= 322 && y < 360 && x > 110)
        fps = x < 284 ? 30 : 60;
    else if (y >= 366 && y < 406 && x > 110)
        gif = x >= 284;
    else if (y >= 414 && y < 452) {
        if (x < 250)
            mouse = !mouse;
        else
            border = !border;
    } else if (y >= 460 && y < 510 && x > 390) {
        BROWSEINFO b{};
        b.hwndOwner = mainWin;
        b.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
        auto pid = SHBrowseForFolder(&b);
        wchar_t path[MAX_PATH];
        if (pid && SHGetPathFromIDList(pid, path))
            folder = path;
        CoTaskMemFree(pid);
    } else if (y > 520 && x > 360 && !lastFile.empty())
        ShellExecute(nullptr, L"open", lastFile.c_str(), nullptr, nullptr, SW_SHOW);
    refresh(mainWin);
}
LRESULT CALLBACK mainProc(HWND w, UINT m, WPARAM k, LPARAM l) {
    try {
        if (m == restarted && restarted) {
            Shell_NotifyIcon(NIM_ADD, &tray);
            return 0;
        }
        switch (m) {
        case WM_PAINT:
            panel(w);
            return 0;
        case WM_CLOSE:
            ShowWindow(w, SW_HIDE);
            return 0;
        case WM_SHOWWINDOW:
            if (!k) {
                fonts.Reset();
                factory.Reset();
            }
            break;
        case WM_LBUTTONUP:
            click(pt(l));
            return 0;
        case WM_HOTKEY:
            launch(int(k));
            return 0;
        case trayEvent:
            if (l == WM_LBUTTONUP)
                show();
            if (l == WM_RBUTTONUP)
                menu();
            return 0;
        case Recording::done:
            if (rec)
                onRecorded();
            return 0;
        case WM_DESTROY:
            Shell_NotifyIcon(NIM_DELETE, &tray);
            for (int i = 1; i <= 4; i++)
                UnregisterHotKey(w, i);
            PostQuitMessage(0);
            return 0;
        }
    } catch (...) {
        complete();
        warn(L"操作未完成，请重试。");
    }
    return DefWindowProc(w, m, k, l);
}
int WINAPI wWinMain(HINSTANCE app, HINSTANCE, LPWSTR, int) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    int code = Recording::worker();
    if (code != -1)
        return code;
    instance = app;
    CoInitialize(nullptr);
    HANDLE mutex = CreateMutex(nullptr, FALSE, L"Local\\SnipCastNative");
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        warn(L"SnipCast 已在托盘中运行");
        return 0;
    }
    wchar_t path[MAX_PATH];
    SHGetFolderPath(nullptr, CSIDL_MYVIDEO, nullptr, 0, path);
    folder = Str(path) + L"\\ScreenRecordings";
    WNDCLASS wc{};
    wc.lpfnWndProc = mainProc;
    wc.hInstance = app;
    wc.lpszClassName = L"SnipCastNative";
    wc.hIcon = LoadIcon(app, MAKEINTRESOURCE(1));
    wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
    RegisterClass(&wc);
    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    RECT r = rect(0, 0, 500, 576);
    AdjustWindowRect(&r, style, FALSE);
    mainWin = CreateWindow(wc.lpszClassName, L"SnipCast", style, (GetSystemMetrics(0) - width(r)) / 2,
                           max(0, (GetSystemMetrics(1) - height(r)) / 2), width(r), height(r), nullptr,
                           nullptr, app, nullptr);
    if (!mainWin)
        return 1;
    tray.hWnd = mainWin;
    tray.uID = 1;
    tray.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    tray.hIcon = wc.hIcon;
    tray.uCallbackMessage = trayEvent;
    wcscpy_s(tray.szTip, 128, L"SnipCast · F1 截图 / Shift+F1 长图 / F3 贴图 / F9 录屏");
    restarted = RegisterWindowMessage(L"TaskbarCreated");
    startup(false);
    if (!Shell_NotifyIcon(NIM_ADD, &tray))
        show();
    int keys[] = {VK_F1, VK_F3, VK_F9, VK_F1};
    for (int i = 0; i < 4; i++)
        if (!RegisterHotKey(mainWin, i + 1, MOD_NOREPEAT | (i == 3 ? MOD_SHIFT : 0), keys[i]))
            say(L"部分快捷键已占用，请退出其他截图工具");
    MSG msg;
    while (GetMessage(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }
    Shell_NotifyIcon(NIM_DELETE, &tray);
    CloseHandle(mutex);
    fonts.Reset();
    factory.Reset();
    CoUninitialize();
    return 0;
}
