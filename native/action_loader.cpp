#include "action.h"
#include <string>
#include <cwchar>
#include <cstdint>
#pragma comment(lib, "user32.lib")

static int runCommand(HWND window, DWORD cookie, HOOKPROC callback, HMODULE module) {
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
    }
    UnmapViewOfFile(request); CloseHandle(mapping);
    return result;
}

int wmain(int argc, wchar_t** argv) {
    const bool serve = argc == 2 && wcscmp(argv[1], L"--serve") == 0;
    if (!serve && (argc != 4 || wcscmp(argv[1], L"--mapping"))) return 1;
    wchar_t path[MAX_PATH]{};
    if (!GetModuleFileNameW(nullptr, path, MAX_PATH)) return 5;
    std::wstring dll(path);
    dll = dll.substr(0, dll.find_last_of(L"\\/") + 1) + L"RFBufferAction32.dll";
    HMODULE module = LoadLibraryW(dll.c_str());
    if (!module) return 5;
    auto callback = reinterpret_cast<HOOKPROC>(GetProcAddress(module, "_ActionHook@12"));
    if (!callback) callback = reinterpret_cast<HOOKPROC>(GetProcAddress(module, "ActionHook"));
    if (!callback) { FreeLibrary(module); return 5; }
    int result = 0;
    if (serve) {
        // Private inherited pipe from our worker. No hook or game operation is
        // performed on startup; every command still has its own mapping/nonce.
        printf("READY RFBufferAction 6\n"); fflush(stdout);
        char line[128];
        while (fgets(line, sizeof(line), stdin)) {
            unsigned long long handle = 0;
            unsigned long cookie = 0;
            char extra = 0;
            if (sscanf_s(line, "%llu %lu %c", &handle, &cookie, &extra, 1u) != 2
                || handle > UINTPTR_MAX || !cookie) { result = 1; break; }
            result = runCommand(reinterpret_cast<HWND>(static_cast<uintptr_t>(handle)), cookie, callback, module);
            printf("RESULT %lu %d\n", cookie, result); fflush(stdout);
            if (result) break; // Never accept another command after uncertain cleanup.
        }
    } else {
        const HWND window = reinterpret_cast<HWND>(static_cast<uintptr_t>(_wcstoui64(argv[2], nullptr, 0)));
        result = runCommand(window, wcstoul(argv[3], nullptr, 0), callback, module);
    }
    FreeLibrary(module);
    return result;
}
