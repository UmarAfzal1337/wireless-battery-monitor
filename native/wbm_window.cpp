// Wireless Battery Monitor — Native Win32 Frameless WebView2 Desktop Window Host
// Compiles to a tiny standalone Windows .exe (~200 KB) with zero .NET / pythonnet dependencies.
// Features:
// - 100% frameless (no traditional white/blue OS title bar)
// - Native Windows 11 rounded corners, shadow, Aero Snap, and 8-edge resize borders
// - Seamless drag/minimize/maximize/restore/close via window.chrome.webview.postMessage(...)
// - Dynamic theme background & border color sync ("bg:#RRGGBB")
// - Single-window focus (re-launching brings existing window to foreground)

#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX

#include <windows.h>
#include <windowsx.h>
#include <dwmapi.h>
#include <objbase.h>
#include <shlobj.h>
#include <shlwapi.h>
#include <shellapi.h>
#include <string>
#include <cwctype>
#include "WebView2.h"

#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "dwmapi.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "version.lib")

static constexpr wchar_t kWindowClass[] = L"WBMFramelessWindowClass";
static constexpr wchar_t kWindowTitle[] = L"Wireless Battery Monitor";
static constexpr int kResizeBorder = 5;

static constexpr DWORD kDwmwaUseImmersiveDarkMode = 20;
static constexpr DWORD kDwmwaWindowCornerPreference = 33;
static constexpr DWORD kDwmwaBorderColor = 34;
static constexpr DWORD kDwmwcpRound = 2;

static HWND g_hwnd = nullptr;
static ICoreWebView2Controller* g_controller = nullptr;
static ICoreWebView2* g_webview = nullptr;
static COLORREF g_bgColor = RGB(9, 13, 22);  // Default Obsidian #090d16
static HBRUSH g_bgBrush = nullptr;
static std::wstring g_targetUrl = L"http://127.0.0.1:47821";
static std::wstring g_dataDir;
static std::wstring g_iconPath;

static COLORREF ParseHexColor(const std::wstring& hex, COLORREF fallback) {
    std::wstring s = hex;
    if (!s.empty() && s[0] == L'#') s.erase(0, 1);
    if (s.size() != 6) return fallback;
    wchar_t* end = nullptr;
    unsigned long val = wcstoul(s.c_str(), &end, 16);
    if (!end || *end != L'\0') return fallback;
    BYTE r = static_cast<BYTE>((val >> 16) & 0xFF);
    BYTE g = static_cast<BYTE>((val >> 8) & 0xFF);
    BYTE b = static_cast<BYTE>(val & 0xFF);
    return RGB(r, g, b);
}

static bool IsDarkColor(COLORREF c) {
    double lum = 0.299 * GetRValue(c) + 0.587 * GetGValue(c) + 0.114 * GetBValue(c);
    return lum < 145.0;
}

static void UpdateWindowThemeColor(COLORREF color) {
    g_bgColor = color;
    if (g_bgBrush) DeleteObject(g_bgBrush);
    g_bgBrush = CreateSolidBrush(g_bgColor);

    if (g_hwnd) {
        BOOL dark = IsDarkColor(g_bgColor) ? TRUE : FALSE;
        DwmSetWindowAttribute(g_hwnd, kDwmwaUseImmersiveDarkMode, &dark, sizeof(dark));
        DwmSetWindowAttribute(g_hwnd, kDwmwaBorderColor, &g_bgColor, sizeof(g_bgColor));
        InvalidateRect(g_hwnd, nullptr, TRUE);
    }

    if (g_controller) {
        ICoreWebView2Controller2* ctrl2 = nullptr;
        if (SUCCEEDED(g_controller->QueryInterface(IID_PPV_ARGS(&ctrl2))) && ctrl2) {
            COREWEBVIEW2_COLOR wvColor = { 255, GetRValue(color), GetGValue(color), GetBValue(color) };
            ctrl2->put_DefaultBackgroundColor(wvColor);
            ctrl2->Release();
        }
    }
}

static void SyncMaximizedStateToWeb() {
    if (!g_webview || !g_hwnd) return;
    bool zoomed = IsZoomed(g_hwnd) != FALSE;
    const wchar_t* js = zoomed
        ? L"window.__wbmSetMaximized && window.__wbmSetMaximized(true);"
        : L"window.__wbmSetMaximized && window.__wbmSetMaximized(false);";
    g_webview->ExecuteScript(js, nullptr);
}

static void LayoutWebView() {
    if (!g_controller || !g_hwnd) return;
    RECT rc{};
    GetClientRect(g_hwnd, &rc);
    int inset = IsZoomed(g_hwnd) ? 0 : kResizeBorder;
    RECT bounds = {
        rc.left + inset,
        rc.top + inset,
        rc.right - inset,
        rc.bottom - inset
    };
    if (bounds.right < bounds.left) bounds.right = bounds.left;
    if (bounds.bottom < bounds.top) bounds.bottom = bounds.top;
    g_controller->put_Bounds(bounds);
}

static void HandleWebMessage(const std::wstring& msg) {
    if (!g_hwnd) return;
    if (msg == L"drag") {
        ReleaseCapture();
        SendMessageW(g_hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0);
    } else if (msg == L"minimize") {
        ShowWindow(g_hwnd, SW_MINIMIZE);
    } else if (msg == L"maximize") {
        ShowWindow(g_hwnd, IsZoomed(g_hwnd) ? SW_RESTORE : SW_MAXIMIZE);
    } else if (msg == L"close") {
        PostMessageW(g_hwnd, WM_CLOSE, 0, 0);
    } else if (msg.rfind(L"bg:", 0) == 0) {
        COLORREF c = ParseHexColor(msg.substr(3), g_bgColor);
        UpdateWindowThemeColor(c);
    }
}

// Minimal COM callback handlers (zero WIL/WRL dependency)
class WebMessageHandler : public ICoreWebView2WebMessageReceivedEventHandler {
    LONG refCount_ = 1;
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_ICoreWebView2WebMessageReceivedEventHandler) {
            *ppv = static_cast<ICoreWebView2WebMessageReceivedEventHandler*>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&refCount_); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = InterlockedDecrement(&refCount_);
        if (r == 0) delete this;
        return r;
    }
    HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2*, ICoreWebView2WebMessageReceivedEventArgs* args) override {
        LPWSTR raw = nullptr;
        if (SUCCEEDED(args->TryGetWebMessageAsString(&raw)) && raw) {
            HandleWebMessage(raw);
            CoTaskMemFree(raw);
        }
        return S_OK;
    }
};

class NewWindowHandler : public ICoreWebView2NewWindowRequestedEventHandler {
    LONG refCount_ = 1;
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_ICoreWebView2NewWindowRequestedEventHandler) {
            *ppv = static_cast<ICoreWebView2NewWindowRequestedEventHandler*>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&refCount_); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = InterlockedDecrement(&refCount_);
        if (r == 0) delete this;
        return r;
    }
    HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2*, ICoreWebView2NewWindowRequestedEventArgs* args) override {
        // Open external links (e.g. GitHub release links) in the user's default browser
        LPWSTR uri = nullptr;
        if (SUCCEEDED(args->get_Uri(&uri)) && uri) {
            ShellExecuteW(nullptr, L"open", uri, nullptr, nullptr, SW_SHOWNORMAL);
            CoTaskMemFree(uri);
        }
        args->put_Handled(TRUE);
        return S_OK;
    }
};

class ControllerCompletedHandler : public ICoreWebView2CreateCoreWebView2ControllerCompletedHandler {
    LONG refCount_ = 1;
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler) {
            *ppv = static_cast<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler*>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&refCount_); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = InterlockedDecrement(&refCount_);
        if (r == 0) delete this;
        return r;
    }
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT result, ICoreWebView2Controller* controller) override {
        if (FAILED(result) || !controller) {
            PostQuitMessage(2);
            return S_OK;
        }
        g_controller = controller;
        g_controller->AddRef();
        g_controller->get_CoreWebView2(&g_webview);

        if (g_webview) {
            ICoreWebView2Settings* settings = nullptr;
            if (SUCCEEDED(g_webview->get_Settings(&settings)) && settings) {
                settings->put_AreDefaultContextMenusEnabled(FALSE);
                settings->put_IsStatusBarEnabled(FALSE);
                settings->put_IsZoomControlEnabled(FALSE);
                settings->put_AreDevToolsEnabled(FALSE);
                settings->Release();
            }

            EventRegistrationToken tok1{}, tok2{};
            auto* msgHandler = new WebMessageHandler();
            g_webview->add_WebMessageReceived(msgHandler, &tok1);
            msgHandler->Release();

            auto* newWinHandler = new NewWindowHandler();
            g_webview->add_NewWindowRequested(newWinHandler, &tok2);
            newWinHandler->Release();

            UpdateWindowThemeColor(g_bgColor);
            LayoutWebView();
            g_controller->put_IsVisible(TRUE);
            g_controller->MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
            g_webview->Navigate(g_targetUrl.c_str());
        }
        return S_OK;
    }
};

class EnvironmentCompletedHandler : public ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler {
    LONG refCount_ = 1;
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler) {
            *ppv = static_cast<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler*>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&refCount_); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = InterlockedDecrement(&refCount_);
        if (r == 0) delete this;
        return r;
    }
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT result, ICoreWebView2Environment* env) override {
        if (FAILED(result) || !env || !g_hwnd) {
            PostQuitMessage(2);
            return S_OK;
        }
        auto* ctrlHandler = new ControllerCompletedHandler();
        env->CreateCoreWebView2Controller(g_hwnd, ctrlHandler);
        ctrlHandler->Release();
        return S_OK;
    }
};

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
        case WM_NCCALCSIZE: {
            if (wParam == TRUE) {
                if (IsZoomed(hwnd)) {
                    auto* params = reinterpret_cast<NCCALCSIZE_PARAMS*>(lParam);
                    HMONITOR mon = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
                    MONITORINFO mi{};
                    mi.cbSize = sizeof(mi);
                    if (GetMonitorInfoW(mon, &mi)) {
                        params->rgrc[0] = mi.rcWork;
                    }
                }
                return 0;
            }
            break;
        }
        case WM_NCHITTEST: {
            if (IsZoomed(hwnd)) return HTCLIENT;
            POINT pt = { GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam) };
            RECT rc{};
            GetWindowRect(hwnd, &rc);
            const int b = kResizeBorder + 2;
            bool left = pt.x < rc.left + b;
            bool right = pt.x >= rc.right - b;
            bool top = pt.y < rc.top + b;
            bool bottom = pt.y >= rc.bottom - b;
            if (top && left) return HTTOPLEFT;
            if (top && right) return HTTOPRIGHT;
            if (bottom && left) return HTBOTTOMLEFT;
            if (bottom && right) return HTBOTTOMRIGHT;
            if (left) return HTLEFT;
            if (right) return HTRIGHT;
            if (top) return HTTOP;
            if (bottom) return HTBOTTOM;
            return HTCLIENT;
        }
        case WM_GETMINMAXINFO: {
            auto* mmi = reinterpret_cast<MINMAXINFO*>(lParam);
            mmi->ptMinTrackSize.x = 580;
            mmi->ptMinTrackSize.y = 440;
            return 0;
        }
        case WM_SIZE: {
            LayoutWebView();
            SyncMaximizedStateToWeb();
            return 0;
        }
        case WM_ERASEBKGND: {
            HDC hdc = reinterpret_cast<HDC>(wParam);
            RECT rc{};
            GetClientRect(hwnd, &rc);
            if (!g_bgBrush) g_bgBrush = CreateSolidBrush(g_bgColor);
            FillRect(hdc, &rc, g_bgBrush);
            return 1;
        }
        case WM_DESTROY: {
            if (g_controller) {
                g_controller->Close();
                g_controller->Release();
                g_controller = nullptr;
            }
            if (g_webview) {
                g_webview->Release();
                g_webview = nullptr;
            }
            if (g_bgBrush) {
                DeleteObject(g_bgBrush);
                g_bgBrush = nullptr;
            }
            PostQuitMessage(0);
            return 0;
        }
    }
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE, LPWSTR, int) {
    // Parse CLI flags: --url <URL> --width <W> --height <H> --data-dir <DIR> --icon <ICO> --bg <#RRGGBB>
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    int width = 1120;
    int height = 760;

    if (argv) {
        for (int i = 1; i < argc; ++i) {
            std::wstring arg = argv[i];
            if (arg == L"--url" && i + 1 < argc) {
                g_targetUrl = argv[++i];
            } else if (arg == L"--width" && i + 1 < argc) {
                width = _wtoi(argv[++i]);
            } else if (arg == L"--height" && i + 1 < argc) {
                height = _wtoi(argv[++i]);
            } else if (arg == L"--data-dir" && i + 1 < argc) {
                g_dataDir = argv[++i];
            } else if (arg == L"--icon" && i + 1 < argc) {
                g_iconPath = argv[++i];
            } else if (arg == L"--bg" && i + 1 < argc) {
                g_bgColor = ParseHexColor(argv[++i], g_bgColor);
            } else if (arg == L"--check-runtime") {
                LPWSTR ver = nullptr;
                HRESULT hr = GetAvailableCoreWebView2BrowserVersionString(nullptr, &ver);
                if (ver) CoTaskMemFree(ver);
                LocalFree(argv);
                return (SUCCEEDED(hr) && ver != nullptr) ? 0 : 2;
            }
        }
        LocalFree(argv);
    }

    if (width < 580) width = 1120;
    if (height < 440) height = 760;

    // Fast pre-check: if WebView2 Runtime isn't installed, exit with code 2 so Python falls back seamlessly
    LPWSTR wvVersion = nullptr;
    HRESULT verHr = GetAvailableCoreWebView2BrowserVersionString(nullptr, &wvVersion);
    bool hasRuntime = SUCCEEDED(verHr) && wvVersion != nullptr;
    if (wvVersion) CoTaskMemFree(wvVersion);
    if (!hasRuntime) return 2;

    // Single-window behavior: if already open, focus it and exit cleanly
    HWND existing = FindWindowW(kWindowClass, nullptr);
    if (existing) {
        if (IsIconic(existing)) ShowWindow(existing, SW_RESTORE);
        ShowWindow(existing, SW_SHOW);
        SetForegroundWindow(existing);
        return 0;
    }

    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);

    g_bgBrush = CreateSolidBrush(g_bgColor);

    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(wc);
    wc.style = CS_HREDRAW | CS_VREDRAW;
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInstance;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = g_bgBrush;
    wc.lpszClassName = kWindowClass;

    HICON hIconBig = nullptr;
    HICON hIconSmall = nullptr;
    if (!g_iconPath.empty()) {
        hIconBig = reinterpret_cast<HICON>(LoadImageW(nullptr, g_iconPath.c_str(), IMAGE_ICON, 64, 64, LR_LOADFROMFILE));
        hIconSmall = reinterpret_cast<HICON>(LoadImageW(nullptr, g_iconPath.c_str(), IMAGE_ICON, 16, 16, LR_LOADFROMFILE));
        wc.hIcon = hIconBig;
        wc.hIconSm = hIconSmall;
    }

    RegisterClassExW(&wc);

    // Center window on primary monitor work area
    RECT workArea{};
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &workArea, 0);
    int screenW = workArea.right - workArea.left;
    int screenH = workArea.bottom - workArea.top;
    int posX = workArea.left + (screenW - width) / 2;
    int posY = workArea.top + (screenH - height) / 2;

    g_hwnd = CreateWindowExW(
        WS_EX_APPWINDOW,
        kWindowClass,
        kWindowTitle,
        WS_OVERLAPPEDWINDOW,
        posX,
        posY,
        width,
        height,
        nullptr,
        nullptr,
        hInstance,
        nullptr
    );

    if (!g_hwnd) {
        CoUninitialize();
        return 1;
    }

    if (hIconBig) SendMessageW(g_hwnd, WM_SETICON, ICON_BIG, reinterpret_cast<LPARAM>(hIconBig));
    if (hIconSmall) SendMessageW(g_hwnd, WM_SETICON, ICON_SMALL, reinterpret_cast<LPARAM>(hIconSmall));

    // Apply Windows 11 native rounded corners, dark frame, matching border, and subtle drop shadow
    DWORD corner = kDwmwcpRound;
    DwmSetWindowAttribute(g_hwnd, kDwmwaWindowCornerPreference, &corner, sizeof(corner));
    MARGINS margins = { 0, 0, 0, 1 };
    DwmExtendFrameIntoClientArea(g_hwnd, &margins);
    UpdateWindowThemeColor(g_bgColor);

    // Force WM_NCCALCSIZE recalculation before showing
    SetWindowPos(g_hwnd, nullptr, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER);

    ShowWindow(g_hwnd, SW_SHOW);
    UpdateWindow(g_hwnd);

    const wchar_t* dataDirPtr = g_dataDir.empty() ? nullptr : g_dataDir.c_str();
    auto* envHandler = new EnvironmentCompletedHandler();
    HRESULT envHr = CreateCoreWebView2EnvironmentWithOptions(nullptr, dataDirPtr, nullptr, envHandler);
    envHandler->Release();
    if (FAILED(envHr)) {
        DestroyWindow(g_hwnd);
        CoUninitialize();
        return 2;
    }

    MSG msg{};
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    CoUninitialize();
    return static_cast<int>(msg.wParam);
}
