#pragma once
#include "core.hpp"

// Keep the encoder and all capture surfaces on the recording thread.
struct Movie {
    ComPtr<IMFSinkWriter> writer;
    DWORD index = 0;
    int w, h;
    Movie(const Str &path, int w, int h, int fps) : w(w), h(h) {
        ComPtr<IMFAttributes> opts;
        check(MFCreateAttributes(&opts, 1));
        opts->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, TRUE);
        check(MFCreateSinkWriterFromURL(path.c_str(), nullptr, opts.Get(), &writer));
        auto format = [&](GUID sub) {
            ComPtr<IMFMediaType> type;
            check(MFCreateMediaType(&type));
            check(type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video));
            check(type->SetGUID(MF_MT_SUBTYPE, sub));
            check(type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive));
            check(MFSetAttributeSize(type.Get(), MF_MT_FRAME_SIZE, w, h));
            check(MFSetAttributeRatio(type.Get(), MF_MT_FRAME_RATE, fps, 1));
            check(MFSetAttributeRatio(type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1));
            return type;
        };
        auto out = format(MFVideoFormat_H264);
        check(out->SetUINT32(MF_MT_AVG_BITRATE, clamp(1LL * w * h * fps / 5, 1500000LL, 60000000LL)));
        check(writer->AddStream(out.Get(), &index));
        auto in = format(MFVideoFormat_RGB32);
        check(in->SetUINT32(MF_MT_DEFAULT_STRIDE, w * 4));
        check(writer->SetInputMediaType(index, in.Get(), nullptr));
        check(writer->BeginWriting());
    }
    void write(Image &a, LONGLONG t, LONGLONG dt) {
        ComPtr<IMFMediaBuffer> buf;
        check(MFCreateMemoryBuffer(w * h * 4, &buf));
        BYTE *dst;
        check(buf->Lock(&dst, nullptr, nullptr));
        memcpy(dst, a.bits, w * h * 4);
        check(buf->Unlock());
        check(buf->SetCurrentLength(w * h * 4));
        ComPtr<IMFSample> sample;
        check(MFCreateSample(&sample));
        check(sample->AddBuffer(buf.Get()));
        check(sample->SetSampleTime(t));
        check(sample->SetSampleDuration(dt));
        check(writer->WriteSample(index, sample.Get()));
    }
    void finish() { check(writer->Finalize()); }
};
struct MediaSession {
    MediaSession() { check(MFStartup(MF_VERSION)); }
    ~MediaSession() { MFShutdown(); }
};

// Desktop duplication for a single unrotated output. Use GDI for spanning
// regions, unavailable outputs and display changes during a recording.
struct Capture {
    ComPtr<ID3D11Device> dev;
    ComPtr<ID3D11DeviceContext> ctx;
    ComPtr<IDXGIOutputDuplication> dup;
    ComPtr<ID3D11Texture2D> staging;
    D3D11_BOX box{};
    bool valid = false;
    Capture(RECT r) {
        if (FAILED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, nullptr, 0,
                                     D3D11_SDK_VERSION, &dev, nullptr, &ctx)))
            return;
        ComPtr<IDXGIDevice> gpu;
        ComPtr<IDXGIAdapter> adapter;
        if (FAILED(dev.As(&gpu)) || FAILED(gpu->GetAdapter(&adapter)))
            return;
        for (UINT i = 0;; ++i) {
            ComPtr<IDXGIOutput> out;
            if (FAILED(adapter->EnumOutputs(i, &out)))
                break;
            DXGI_OUTPUT_DESC desc{};
            if (FAILED(out->GetDesc(&desc)) || desc.Rotation != DXGI_MODE_ROTATION_IDENTITY)
                continue;
            RECT bounds = desc.DesktopCoordinates, clip;
            if (!IntersectRect(&clip, &bounds, &r) || !EqualRect(&clip, &r))
                continue;
            ComPtr<IDXGIOutput1> output;
            if (FAILED(out.As(&output)))
                break;
            OffsetRect(&r, -bounds.left, -bounds.top);
            box = {UINT(r.left), UINT(r.top), 0, UINT(r.right), UINT(r.bottom), 1};
            D3D11_TEXTURE2D_DESC info{};
            info.Width = width(r);
            info.Height = height(r);
            info.MipLevels = info.ArraySize = 1;
            info.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
            info.SampleDesc.Count = 1;
            info.Usage = D3D11_USAGE_STAGING;
            info.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
            if (SUCCEEDED(dev->CreateTexture2D(&info, nullptr, &staging)))
                output->DuplicateOutput(dev.Get(), &dup);
            break;
        }
    }
    bool read(Image &image) {
        if (!dup)
            return false;
        DXGI_OUTDUPL_FRAME_INFO info{};
        ComPtr<IDXGIResource> frame;
        HRESULT hr = dup->AcquireNextFrame(5, &info, &frame);
        if (hr == DXGI_ERROR_WAIT_TIMEOUT)
            return valid;
        if (FAILED(hr)) {
            dup.Reset();
            return false;
        }
        ComPtr<ID3D11Texture2D> tex;
        if (SUCCEEDED(frame.As(&tex)))
            ctx->CopySubresourceRegion(staging.Get(), 0, 0, 0, 0, tex.Get(), 0, &box);
        dup->ReleaseFrame();
        if (!tex)
            return false;
        D3D11_MAPPED_SUBRESOURCE mapped{};
        if (FAILED(ctx->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped)))
            return false;
        for (int y = 0; y < image.h; y++)
            memcpy(image.row(y), (BYTE *)mapped.pData + y * mapped.RowPitch, image.w * 4);
        ctx->Unmap(staging.Get(), 0);
        valid = true;
        return true;
    }
};
void cursor(Image &a, int x, int y) {
    CURSORINFO ci{sizeof(ci)};
    ICONINFO icon{};
    if (GetCursorInfo(&ci) && ci.flags == CURSOR_SHOWING && GetIconInfo(ci.hCursor, &icon)) {
        DrawIconEx(a.dc, ci.ptScreenPos.x - x - icon.xHotspot, ci.ptScreenPos.y - y - icon.yHotspot,
                   ci.hCursor, 0, 0, 0, nullptr, DI_NORMAL);
        DeleteObject(icon.hbmColor);
        DeleteObject(icon.hbmMask);
    }
}
struct Recording {
    inline static void (*frameObserver)(Image &) = nullptr;
    RECT area{};
    Str path;
    int fps = 30;
    bool mouse = true, gif = false;
    HWND owner{};
    HANDLE stop{}, thread{};
    ULONGLONG start{};
    HRESULT error = S_OK;
    bool cancel = false;
    static constexpr UINT done = WM_APP + 4;
    ~Recording() {
        if (stop)
            CloseHandle(stop);
        if (thread)
            CloseHandle(thread);
    }
    // The same executable handles one recording in a short-lived process.
    // Only inherited, unnamed handles connect the tray and its encoder.
    struct Job {
        RECT area;
        int fps;
        bool gif, mouse;
        HANDLE stop, parent;
        wchar_t path[1024];
    };
    void begin() {
        start = GetTickCount64();
        SECURITY_ATTRIBUTES inherit{sizeof(inherit), nullptr, TRUE};
        stop = CreateEvent(&inherit, TRUE, FALSE, nullptr);
        if (!stop)
            throw E_FAIL;
        thread = CreateThread(nullptr, 0, run, this, 0, nullptr);
        if (!thread)
            throw E_FAIL;
    }
    HRESULT child() {
        if (path.size() >= 1024)
            return E_INVALIDARG;
        SECURITY_ATTRIBUTES inherit{sizeof(inherit), nullptr, TRUE};
        HANDLE parent =
            OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, TRUE, GetCurrentProcessId());
        if (!parent)
            return E_FAIL;
        HANDLE map =
            CreateFileMapping(INVALID_HANDLE_VALUE, &inherit, PAGE_READWRITE, 0, sizeof(Job), nullptr);
        auto job = (Job *)MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, sizeof(Job));
        if (!job) {
            CloseHandle(parent);
            if (map)
                CloseHandle(map);
            return E_FAIL;
        }
        *job = {area, fps, gif, mouse, stop, parent, {}};
        wcscpy_s(job->path, 1024, path.c_str());
        UnmapViewOfFile(job);
        wchar_t exe[32768], cmd[100];
        GetModuleFileName(nullptr, exe, 32768);
        swprintf_s(cmd, 100, L"SnipCast.exe --encode %llu", (unsigned long long)map);
        STARTUPINFOW si{sizeof(si)};
        PROCESS_INFORMATION pi{};
        bool ok =
            CreateProcess(exe, cmd, nullptr, nullptr, TRUE, CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi);
        if (!ok) {
            CloseHandle(parent);
            CloseHandle(map);
            return E_FAIL;
        }
        CloseHandle(parent);
        CloseHandle(map);
        CloseHandle(pi.hThread);
        WaitForSingleObject(pi.hProcess, INFINITE);
        DWORD result = E_FAIL;
        GetExitCodeProcess(pi.hProcess, &result);
        CloseHandle(pi.hProcess);
        return result == 0 ? S_OK : FAILED(HRESULT(result)) ? HRESULT(result) : E_FAIL;
    }
    static DWORD WINAPI run(void *data) {
        auto &r = *(Recording *)data;
        r.error = r.child();
        PostMessage(r.owner, done, 0, 0);
        return 0;
    }
    static int worker() {
        int count = 0;
        auto args = CommandLineToArgvW(GetCommandLine(), &count);
        if (!args || count != 3 || wcscmp(args[1], L"--encode")) {
            if (args)
                LocalFree(args);
            return -1;
        }
        auto map = (HANDLE)wcstoull(args[2], nullptr, 10);
        LocalFree(args);
        auto p = (const Job *)MapViewOfFile(map, FILE_MAP_READ, 0, 0, sizeof(Job));
        if (!p)
            return E_INVALIDARG;
        Job job = *p;
        UnmapViewOfFile(p);
        CloseHandle(map);
        wchar_t src[32768], exe[32768];
        DWORD len = 32768;
        if (!QueryFullProcessImageName(job.parent, 0, src, &len) ||
            !GetModuleFileName(nullptr, exe, 32768) || _wcsicmp(src, exe) ||
            WaitForSingleObject(job.parent, 0) != WAIT_TIMEOUT ||
            WaitForSingleObject(job.stop, 0) != WAIT_TIMEOUT || (job.fps != 30 && job.fps != 60))
            return E_INVALIDARG;
        Recording r;
        r.area = job.area;
        r.fps = job.fps;
        r.gif = job.gif;
        r.mouse = job.mouse;
        r.stop = job.stop;
        r.path = job.path;
        try {
            r.encode(job.parent);
        } catch (HRESULT hr) {
            return hr;
        } catch (...) {
            return E_FAIL;
        }
        return 0;
    }
    void encode(HANDLE parent) {
        HANDLE signals[] = {stop, parent};
        Apartment apt;
        int w = width(area), h = height(area), rate = gif ? 15 : fps;
        unique_ptr<MediaSession> media;
        unique_ptr<Movie> video;
        unique_ptr<Encoder> animation;
        if (gif)
            animation = make_unique<Encoder>(path, true);
        else {
            media = make_unique<MediaSession>();
            video = make_unique<Movie>(path, w, h, rate);
        }
        Capture screen(area);
        Image raw(w, h);
        Pic frame = mouse ? make_unique<Image>(w, h) : nullptr;
        LONGLONG origin = GetTickCount64(), n = 0;
        do {
            bool first = !screen.valid;
            bool dx = screen.read(raw);
            if (dx && first) {
                // Some display drivers supply a stale or unrelated surface on
                // duplication startup. Verify a coarse grid against the desktop.
                Image reference(w, h);
                reference.grab(area.left, area.top);
                int mismatch = 0;
                for (int y = 0; y < 8; y++)
                    for (int x = 0; x < 8; x++) {
                        int j = (y * 2 + 1) * h / 16, i = (x * 2 + 1) * w / 16;
                        Pixel a = reference.row(j)[i], b = raw.row(j)[i];
                        for (int shift : {0, 8, 16})
                            if (abs(int(a >> shift & 255) - int(b >> shift & 255)) > 12) {
                                mismatch++;
                                break;
                            }
                    }
                if (mismatch > 12) {
                    screen.dup.Reset();
                    dx = false;
                }
            }
            if (!dx)
                raw.grab(area.left, area.top);
            if (frameObserver)
                frameObserver(raw);
            Image &a = mouse ? *frame : raw;
            if (mouse) {
                raw.draw(frame->dc);
                cursor(*frame, area.left, area.top);
                GdiFlush();
            }
            if (gif)
                animation->write(a, 7);
            else
                video->write(a, n * 10000000 / rate, 10000000 / rate);
            LONGLONG now = GetTickCount64() - origin;
            n = max(n + 1, now * rate / 1000);
            if (WaitForMultipleObjects(2, signals, FALSE, DWORD(max(0LL, n * 1000 / rate - now))) !=
                WAIT_TIMEOUT)
                break;
        } while (true);
        if (gif)
            animation->finish();
        else
            video->finish();
    }
};
