#pragma once
#include <windows.h>
#include <cstdio>

// Separate protocol and DLL from the approved ping-only diagnostic.
constexpr DWORD kActionMagic = 0x52464136;
constexpr wchar_t kActionMessage[] = L"RFBuffer.SingleAction.v6";
enum ActionResult : DWORD {
    Pending = 0, Validated = 1, InvokedUnconfirmed = 2,
    WrongCharacter = 10, WrongTarget = 11, WrongGuild = 12,
    WrongSkill = 13, OutOfRange = 14, Busy = 15, LayoutMismatch = 16,
    Expired = 17, ReadFault = 18, CallFault = 19, AlreadyBuffed = 20,
    TargetStateUnavailable = 21, ClientCooldown = 22
};
struct Action {
    DWORD magic, pid, tid, cookie, deadline, execute;
    DWORD avatar, avatarId, target, targetId;
    DWORD buffPid, buffAvatar; // Optional verified recipient client; read-only.
    DWORD hotbarRow, hotbarSlot; // 1-based; validated before any indexed access.
    DWORD buffId, bindingMode, buffSkill; // Whitelisted ability; 0=bar, 1=owned spellbook.
    char targetName[32];
    char casterName[32]; // Actual name from the freshly verified selected client.
    char mapCode[32]; // Actual world map, not the map selected for browsing.
    volatile LONG phase; // 0 pending, 1 running, 2 finished, -1 cancelled
    DWORD result, callbackPid, callbackTid, invoked;
};
static_assert(sizeof(Action) == 184, "IPC ABI must be identical in x86 and x64");
inline void actionMappingName(wchar_t (&name)[96], DWORD pid, DWORD cookie) {
    swprintf_s(name, L"Local\\RFBufferAction-%lu-%08lx", pid, cookie);
}
