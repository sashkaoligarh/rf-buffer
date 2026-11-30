#include "probe.h"
#include <string>
#include <cwchar>
#include <cstdint>
#pragma comment(lib, "user32.lib")

bool isJastip(HWND hwnd, DWORD pid) {
    wchar_t cls[128]{};
    GetClassNameW(hwnd, cls, 128);
    if (wcscmp(cls, L"D3D Window")) return false;
    HANDLE process = OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (!process) return false;
    DWORD avatar = 0, vtable = 0;
    char name[32]{};
    SIZE_T count = 0;
    bool valid = ReadProcessMemory(process, reinterpret_cast<void*>(0x233B5F8), &avatar, 4, &count)
        && count == 4 && avatar >= 0x10000
        && ReadProcessMemory(process, reinterpret_cast<void*>(avatar), &vtable, 4, &count)
        && count == 4 && vtable == 0xA41E4C
        && ReadProcessMemory(process, reinterpret_cast<void*>(avatar + 16), name, 32, &count)
        && count == 32 && memchr(name, 0, 32) && strcmp(name, "JASTIP") == 0;
    CloseHandle(process);
    return valid;
}

int probe(HWND hwnd, bool selfTest) {
    DWORD pid = 0;
    DWORD tid = GetWindowThreadProcessId(hwnd, &pid);
    if (!tid || !pid) { printf("invalid_window\n"); return 2; }
    if (!selfTest && !isJastip(hwnd, pid)) { printf("not_JASTIP\n"); return 3; }
    wchar_t path[MAX_PATH]{};
    if (!GetModuleFileNameW(nullptr, path, MAX_PATH)) return 4;
    std::wstring dll(path);
    dll = dll.substr(0, dll.find_last_of(L"\\/") + 1) + L"RFBufferProbe32.dll";
    HMODULE module = LoadLibraryW(dll.c_str());
    if (!module) { printf("load_failed %lu\n", GetLastError()); return 4; }
    HOOKPROC hookProc = reinterpret_cast<HOOKPROC>(GetProcAddress(module, "_ProbeHook@12"));
    if (!hookProc) hookProc = reinterpret_cast<HOOKPROC>(GetProcAddress(module, "ProbeHook"));
    if (!hookProc) { FreeLibrary(module); return 5; }
    const DWORD cookie = GetTickCount() ^ GetCurrentProcessId() ^ 0x87b45921;
    wchar_t name[96]; mappingName(name, pid, cookie);
    HANDLE mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Probe), name);
    const DWORD mappingError = GetLastError();
    if (!mapping || mappingError == ERROR_ALREADY_EXISTS) {
        if (mapping) CloseHandle(mapping); FreeLibrary(module); return 6;
    }
    auto p = static_cast<Probe*>(MapViewOfFile(mapping, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, sizeof(Probe)));
    if (!p) { CloseHandle(mapping); FreeLibrary(module); return 7; }
    *p = Probe{kMagic, pid, tid, cookie, 0, 0, 0};
    const HWND foreground = GetForegroundWindow();
    HHOOK hook = SetWindowsHookExW(WH_GETMESSAGE, hookProc, module, tid);
    int result = 8;
    if (hook) {
        const UINT message = RegisterWindowMessageW(kMessage);
        if (message && PostMessageW(hwnd, message, cookie, 0)) {
            for (unsigned i = 0; i < 200 && p->status == 0; ++i) Sleep(10);
            result = p->status == 1 && p->callbackPid == pid && p->callbackTid == tid ? 0 : 9;
        }
        if (!UnhookWindowsHookEx(hook)) { result = 10; }
    }
    printf("{\"result\":%d,\"pid\":%lu,\"tid\":%lu,\"callback_pid\":%lu,\"callback_tid\":%lu,\"foreground_unchanged\":%s}\n",
        result, pid, tid, p->callbackPid, p->callbackTid, GetForegroundWindow() == foreground ? "true" : "false");
    UnmapViewOfFile(p); CloseHandle(mapping); FreeLibrary(module);
    return result;
}

int wmain(int argc, wchar_t** argv) {
    if (argc == 2 && wcscmp(argv[1], L"--test-window") == 0) {
        WNDCLASSW cls{}; cls.lpfnWndProc = DefWindowProcW; cls.hInstance = GetModuleHandleW(nullptr);
        cls.lpszClassName = L"RFBufferProbeTest";
        if (!RegisterClassW(&cls)) return 11;
        HWND window = CreateWindowW(cls.lpszClassName, L"RFBuffer probe test", 0, 0, 0, 1, 1, nullptr, nullptr, cls.hInstance, nullptr);
        if (!window) return 12;
        printf("%llu\n", static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(window))); fflush(stdout);
        SetTimer(window, 1, 10000, nullptr);
        MSG msg{};
        while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
            if (msg.message == WM_TIMER || msg.message == WM_CLOSE) break;
            TranslateMessage(&msg); DispatchMessageW(&msg);
        }
        DestroyWindow(window); return 0;
    }
    if (argc == 3 && wcscmp(argv[1], L"--test-probe") == 0) {
        HWND window = reinterpret_cast<HWND>(static_cast<uintptr_t>(_wcstoui64(argv[2], nullptr, 0)));
        wchar_t cls[128]{}; GetClassNameW(window, cls, 128);
        if (wcscmp(cls, L"RFBufferProbeTest")) return 13;
        return probe(window, true);
    }
    if (argc == 4 && wcscmp(argv[1], L"--probe") == 0 && wcscmp(argv[3], L"--allow-load") == 0) {
        return probe(reinterpret_cast<HWND>(static_cast<uintptr_t>(_wcstoui64(argv[2], nullptr, 0))), false);
    }
    printf("Ping-only diagnostic. Test: --test-window / --test-probe HWND. Game: --probe HWND --allow-load.\n");
    return 1;
}
