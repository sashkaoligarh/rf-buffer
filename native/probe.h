#pragma once
#include <windows.h>
#include <cstdio>
constexpr DWORD kMagic = 0x52464231;
constexpr wchar_t kMessage[] = L"RFBuffer.MainThreadProbe.v1";
struct Probe {
    DWORD magic, pid, tid, cookie;
    volatile LONG status;
    DWORD callbackPid, callbackTid;
};
inline void mappingName(wchar_t (&name)[96], DWORD pid, DWORD cookie) {
    swprintf_s(name, L"Local\\RFBufferProbe-%lu-%08lx", pid, cookie);
}
