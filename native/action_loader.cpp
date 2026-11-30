#include "action.h"
#include <string>
#include <cwchar>
#include <cstdint>
#pragma comment(lib, "user32.lib")

int wmain(int argc, wchar_t** argv) {
    if (argc != 4 || wcscmp(argv[1], L"--mapping")) return 1;
    const HWND window = reinterpret_cast<HWND>(static_cast<uintptr_t>(_wcstoui64(argv[2], nullptr, 0)));
    const DWORD cookie = wcstoul(argv[3], nullptr, 0);
    DWORD pid = 0;
    const DWORD tid = GetWindowThreadProcessId(window, &pid);
    if (!pid || !tid || !cookie) return 2;
    wchar_t name[96]; actionMappingName(name, pid, cookie);
    HANDLE mapping = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, name);
    if (!mapping) return 3;
    auto request = static_cast<Action*>(MapViewOfFile(mapping, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, sizeof(Action)));
    if (!request) { CloseHandle(mapping); return 4; }
    int result = 5;
    if (request->magic == kActionMagic && request->pid == pid && request->tid == tid && request->cookie == cookie) {
        wchar_t path[MAX_PATH]{};
        if (GetModuleFileNameW(nullptr, path, MAX_PATH)) {
            std::wstring dll(path);
            dll = dll.substr(0, dll.find_last_of(L"\\/") + 1) + L"RFBufferAction32.dll";
            HMODULE module = LoadLibraryW(dll.c_str());
            if (module) {
                auto callback = reinterpret_cast<HOOKPROC>(GetProcAddress(module, "_ActionHook@12"));
                if (!callback) callback = reinterpret_cast<HOOKPROC>(GetProcAddress(module, "ActionHook"));
                HHOOK hook = callback ? SetWindowsHookExW(WH_GETMESSAGE, callback, module, tid) : nullptr;
                if (hook) {
                    const UINT message = RegisterWindowMessageW(kActionMessage);
                    if (message && PostMessageW(window, message, cookie, 0)) {
                        for (unsigned i = 0; i < 200 && request->phase != 2; ++i) Sleep(10);
                        result = request->phase == 2 ? 0 : 6;
                    }
                    InterlockedCompareExchange(&request->phase, -1, 0);
                    if (!UnhookWindowsHookEx(hook)) result = 7;
                }
                FreeLibrary(module);
            }
        }
    }
    UnmapViewOfFile(request); CloseHandle(mapping);
    return result;
}
