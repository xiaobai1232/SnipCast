#pragma once
#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <shlobj.h>
#include <dwmapi.h>
#include <d2d1.h>
#include <dwrite.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <wincodec.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <memory>
#include <string>
#include <vector>
#include <unordered_map>
using Microsoft::WRL::ComPtr;
using namespace std;
using Pixel = unsigned;
using Str = wstring;
int width(RECT r) { return r.right - r.left; }
int height(RECT r) { return r.bottom - r.top; }
RECT rect(int x, int y, int w, int h) { return {x, y, x + w, y + h}; }
RECT desktop() {
    return rect(GetSystemMetrics(76), GetSystemMetrics(77), GetSystemMetrics(78), GetSystemMetrics(79));
}
Str dimensions(int w, int h) { return to_wstring(w) + L" × " + to_wstring(h); }
void check(HRESULT hr) {
    if (FAILED(hr))
        throw hr;
}
struct Apartment {
    Apartment() { check(CoInitializeEx(nullptr, COINIT_MULTITHREADED)); }
    ~Apartment() { CoUninitialize(); }
};

struct Image {
    int w, h;
    HDC dc;
    HBITMAP bmp;
    HGDIOBJ old;
    Pixel *bits;
    BITMAPINFO info{};
    Image(int x, int y) : w(x), h(y) {
        if (w <= 0 || h <= 0 || 1LL * w * h > 400000000)
            throw E_INVALIDARG;
        info.bmiHeader = {sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB};
        dc = CreateCompatibleDC(nullptr);
        bmp = CreateDIBSection(dc, &info, DIB_RGB_COLORS, (void **)&bits, nullptr, 0);
        if (!bmp || !dc) {
            DeleteObject(bmp);
            DeleteDC(dc);
            throw E_OUTOFMEMORY;
        }
        old = SelectObject(dc, bmp);
    }
    Image(const Image &) = delete;
    ~Image() {
        SelectObject(dc, old);
        DeleteObject(bmp);
        DeleteDC(dc);
    }
    Pixel *row(int y) { return bits + size_t(y) * w; }
    void grab(int x, int y) {
        HDC src = GetDC(nullptr);
        bool ok = BitBlt(dc, 0, 0, w, h, src, x, y, SRCCOPY);
        ReleaseDC(nullptr, src);
        GdiFlush();
        if (!ok)
            throw E_FAIL;
    }
    unique_ptr<Image> crop(RECT r) {
        auto a = make_unique<Image>(width(r), height(r));
        BitBlt(a->dc, 0, 0, a->w, a->h, dc, r.left, r.top, SRCCOPY);
        GdiFlush();
        return a;
    }
    void draw(HDC dst, int x = 0, int y = 0) { BitBlt(dst, x, y, w, h, dc, 0, 0, SRCCOPY); }
    void scale(HDC dst, RECT r) {
        SetStretchBltMode(dst, HALFTONE);
        SetBrushOrgEx(dst, 0, 0, nullptr);
        StretchBlt(dst, r.left, r.top, width(r), height(r), dc, 0, 0, w, h, SRCCOPY);
    }
};
using Pic = unique_ptr<Image>;
bool clipboard(HWND hwnd, UINT fmt, const void *src, size_t len, const void *hdr = nullptr, size_t n = 0) {
    HGLOBAL mem = GlobalAlloc(GMEM_MOVEABLE, n + len);
    auto p = (BYTE *)GlobalLock(mem);
    if (!p) {
        GlobalFree(mem);
        return false;
    }
    if (n)
        memcpy(p, hdr, n);
    memcpy(p + n, src, len);
    GlobalUnlock(mem);
    if (OpenClipboard(hwnd)) {
        if (EmptyClipboard() && SetClipboardData(fmt, mem))
            mem = nullptr;
        CloseClipboard();
    }
    if (mem)
        GlobalFree(mem);
    return !mem;
}
bool copyImage(HWND hwnd, Image &im) {
    GdiFlush();
    return clipboard(hwnd, CF_DIB, im.bits, 4ULL * im.w * im.h, &im.info.bmiHeader,
                     sizeof(BITMAPINFOHEADER));
}
Str stamp() {
    SYSTEMTIME t;
    GetLocalTime(&t);
    wchar_t s[64];
    swprintf_s(s, 64, L"%04u%02u%02u_%02u%02u%02u_%03u", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute,
               t.wSecond, t.wMilliseconds);
    return s;
}
struct Encoder {
    ComPtr<IWICImagingFactory> factory;
    ComPtr<IWICStream> stream;
    ComPtr<IWICBitmapEncoder> enc;
    bool gif;
    Encoder(const Str &path, bool animated) : gif(animated) {
        check(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                               IID_PPV_ARGS(&factory)));
        check(factory->CreateStream(&stream));
        check(stream->InitializeFromFilename(path.c_str(), GENERIC_WRITE));
        check(
            factory->CreateEncoder(gif ? GUID_ContainerFormatGif : GUID_ContainerFormatPng, nullptr, &enc));
        check(enc->Initialize(stream.Get(), WICBitmapEncoderNoCache));
    }
    void write(Image &a, int delay = 0) {
        GdiFlush();
        ComPtr<IWICBitmapFrameEncode> frame;
        check(enc->CreateNewFrame(&frame, nullptr));
        check(frame->Initialize(nullptr));
        check(frame->SetSize(a.w, a.h));
        GUID format = gif ? GUID_WICPixelFormat8bppIndexed : GUID_WICPixelFormat24bppBGR;
        check(frame->SetPixelFormat(&format));
        if (gif) {
            ComPtr<IWICMetadataQueryWriter> meta;
            check(frame->GetMetadataQueryWriter(&meta));
            PROPVARIANT v{};
            v.vt = VT_UI2;
            v.uiVal = delay;
            check(meta->SetMetadataByName(L"/grctlext/Delay", &v));
        }
        ComPtr<IWICBitmap> bmp;
        check(factory->CreateBitmapFromMemory(a.w, a.h, GUID_WICPixelFormat32bppBGR, a.w * 4, a.w * a.h * 4,
                                              (BYTE *)a.bits, &bmp));
        ComPtr<IWICBitmapSource> source;
        check(WICConvertBitmapSource(format, bmp.Get(), &source));
        check(frame->WriteSource(source.Get(), nullptr));
        check(frame->Commit());
    }
    void finish() { check(enc->Commit()); }
};
Str folder;
bool saveImage(HWND hwnd, Image &im) {
    wchar_t name[MAX_PATH];
    wcscpy_s(name, MAX_PATH, (L"Snip_" + stamp() + L".png").c_str());
    OPENFILENAMEW o{sizeof(o)};
    o.hwndOwner = hwnd;
    o.lpstrFilter = L"PNG (*.png)\0*.png\0";
    o.lpstrFile = name;
    o.nMaxFile = MAX_PATH;
    o.lpstrDefExt = L"png";
    o.lpstrInitialDir = folder.c_str();
    o.Flags = OFN_OVERWRITEPROMPT | OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST;
    if (!GetSaveFileName(&o))
        return false;
    Encoder writer(name, false);
    writer.write(im);
    writer.finish();
    return true;
}
