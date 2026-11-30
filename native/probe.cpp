// Deliberately PING ONLY. No game offsets, input APIs or gameplay calls.
#include "probe.h"
extern "C" __declspec(dllexport) LRESULT CALLBACK ProbeHook(int code, WPARAM wp, LPARAM lp) {
    if (code == HC_ACTION && wp == PM_REMOVE) {
        const MSG* msg = reinterpret_cast<const MSG*>(lp);
        static const UINT ping = RegisterWindowMessageW(kMessage);
        if (ping && msg && msg->message == ping) {
            const DWORD pid = GetCurrentProcessId();
            wchar_t name[96];
            mappingName(name, pid, static_cast<DWORD>(msg->wParam));
            HANDLE mapping = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, name);
            if (mapping) {
                auto p = static_cast<Probe*>(MapViewOfFile(mapping, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, sizeof(Probe)));
                if (p) {
                    if (p->magic == kMagic && p->pid == pid && p->tid == GetCurrentThreadId()
                        && p->cookie == msg->wParam && p->status == 0) {
                        p->callbackPid = pid;
                        p->callbackTid = GetCurrentThreadId();
                        InterlockedExchange(&p->status, 1);
                    }
                    UnmapViewOfFile(p);
                }
                CloseHandle(mapping);
            }
        }
    }
    return CallNextHookEx(nullptr, code, wp, lp);
}
BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) DisableThreadLibraryCalls(module);
    return TRUE;
}
