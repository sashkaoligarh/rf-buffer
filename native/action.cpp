// Experimental single action. Never compiled into RFBufferProbe32.dll.
#include "action.h"
#include "action_fingerprints.h"
#include "effect_fingerprints.h"
#include <cstring>
#include <cmath>

static DWORD word(DWORD address) { return *reinterpret_cast<const DWORD*>(address); }
static bool named(DWORD address, const char* expected) {
    const char* value = reinterpret_cast<const char*>(address);
    return memchr(value, 0, 32) && strcmp(value, expected) == 0;
}
static bool guildAllowed(DWORD actor) {
    const char* guild = reinterpret_cast<const char*>(actor + 0x3fd4);
    return memchr(guild, 0, 32) && (!_stricmp(guild, "Espada") || !_stricmp(guild, "Espadaa"));
}
static bool readGame(HANDLE process, DWORD address, void* output, SIZE_T size) {
    if (!process) { memcpy(output, reinterpret_cast<const void*>(address), size); return true; }
    SIZE_T copied = 0;
    return ReadProcessMemory(process, reinterpret_cast<const void*>(address), output, size, &copied)
        && copied == size;
}
static DWORD field(const BYTE* data, SIZE_T offset) {
    DWORD value = 0; memcpy(&value, data + offset, sizeof(value)); return value;
}
static DWORD checkSpeedBuff(DWORD actor, DWORD skillCode, HANDLE process = nullptr) {
    const DWORD applied = actor + 0x384;
    BYTE header[0x2c], after[0x2c];
    if (!readGame(process, applied, header, sizeof(header))) return TargetStateUnavailable;
    const DWORD slots = field(header, 4);
    const BYTE count = header[0x19], capacity = header[0x1e];
    DWORD allocated = 0;
    if (capacity != 8 || count > capacity || slots < 0x10000
        || slots > 0xffffffff - 8 * 0x5c || slots % 4
        || field(header, 0x28) != actor + 0x54c) return LayoutMismatch;
    if (!readGame(process, slots - 4, &allocated, sizeof(allocated))) return TargetStateUnavailable;
    if (allocated != capacity) return LayoutMismatch;
    bool present = false;
    for (BYTE index = 0; index < count; ++index) {
        const DWORD effect = slots + index * 0x5c;
        BYTE record[0x1c], again[0x1c];
        if (!readGame(process, effect, record, sizeof(record))) return TargetStateUnavailable;
        if (field(record, 0) != 0xa425ec || field(record, 4) == 0xffffffff) return LayoutMismatch;
        if (field(record, 8) == skillCode && record[0x18] == 1) {
            constexpr char speed[] = "\xd3\xf1\xea\xee\xf0\xe5\xed\xe8\xe5";
            const DWORD definition = field(record, 0x10);
            if (definition < 0x10000 || definition > 0xffffff80 || definition % 4) return LayoutMismatch;
            char name[32];
            if (!readGame(process, definition + 0x50, name, sizeof(name))) return TargetStateUnavailable;
            if (!memchr(name, 0, sizeof(name)) || strcmp(name, speed)) return LayoutMismatch;
            present = true;
        }
        if (!readGame(process, effect, again, sizeof(again)) || memcmp(record, again, sizeof(record)))
            return TargetStateUnavailable;
    }
    if (!readGame(process, applied, after, sizeof(after)) || field(after, 4) != slots
        || after[0x19] != count || after[0x1e] != capacity
        || field(after, 0x28) != field(header, 0x28)) return TargetStateUnavailable;
    return present ? AlreadyBuffed : Validated;
}
static DWORD checkRecipientClient(HANDLE process, const Action* request, DWORD skillCode) {
    DWORD avatar = 0, again = 0;
    BYTE header[0x30], after[0x30];
    if (!effectFingerprintsMatch(process)
        || !readGame(process, 0x233b5f8, &avatar, sizeof(avatar))
        || avatar != request->buffAvatar || avatar < 0x10000 || avatar > 0xffffa000 || avatar % 4
        || !readGame(process, avatar, header, sizeof(header))) return TargetStateUnavailable;
    if (field(header, 0) != 0xa41e4c || field(header, 8) != request->targetId
        || !memchr(header + 16, 0, 32) || strcmp(reinterpret_cast<const char*>(header + 16), request->targetName))
        return TargetStateUnavailable;
    const DWORD result = checkSpeedBuff(avatar, skillCode, process);
    if (!readGame(process, 0x233b5f8, &again, sizeof(again)) || again != avatar
        || !readGame(process, avatar, after, sizeof(after)) || memcmp(header, after, sizeof(header)))
        return TargetStateUnavailable;
    return result == LayoutMismatch ? TargetStateUnavailable : result;
}
static DWORD checkTargetBuff(const Action* request, DWORD skillCode) {
    if (!request->buffPid && !request->buffAvatar) {
        // Foreign APPLIED_SF can retain Speed after death/respawn. Validate the
        // readable layout, but only the recipient's own client may veto a new
        // explicit request on the basis that Speed is already active.
        const DWORD result = checkSpeedBuff(request->target, skillCode);
        return result == AlreadyBuffed ? Validated : result;
    }
    if (!request->buffPid || !request->buffAvatar || request->buffPid == GetCurrentProcessId())
        return TargetStateUnavailable;
    HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, FALSE, request->buffPid);
    if (!process) return TargetStateUnavailable;
    const DWORD result = checkRecipientClient(process, request, skillCode);
    CloseHandle(process);
    return result;
}
static DWORD validate(const Action* request, DWORD* managerOut, DWORD* skillOut) {
    if (static_cast<LONG>(GetTickCount() - request->deadline) >= 0) return Expired;
    if (request->hotbarRow < 1 || request->hotbarRow > 5
        || request->hotbarSlot < 1 || request->hotbarSlot > 10) return WrongSkill;
    const DWORD rowIndex = request->hotbarRow - 1, slotIndex = request->hotbarSlot - 1;
    if (!actionFingerprintsMatch() || !effectFingerprintsMatch()) return LayoutMismatch;
    const DWORD avatar = word(0x233b5f8);
    if (!avatar || avatar != request->avatar || word(avatar) != 0xa41e4c
        || word(avatar + 8) != request->avatarId || !request->casterName[0]
        || !named(avatar + 16, request->casterName)) return WrongCharacter;
    const DWORD target = request->target;
    if (!target || target == avatar || word(target) != 0xa41fd4
        || word(target + 8) != request->targetId || !named(target + 16, request->targetName)) return WrongTarget;
    const DWORD actors = word(0x233b5f0), begin = word(actors + 16), end = word(actors + 20);
    if (end < begin || (end - begin) % 4 || end - begin > 4096 * 4) return LayoutMismatch;
    unsigned matches = 0;
    for (DWORD current = begin; current < end; current += 4) {
        const DWORD actor = word(current);
        if (actor && named(actor + 16, request->targetName)) {
            if (actor != target) return WrongTarget;
            ++matches;
        }
    }
    if (matches != 1) return WrongTarget;
    if (!guildAllowed(target)) return WrongGuild;
    const DWORD ui = word(0x233b680), manager = word(0x23db0ac);
    if (ui != manager + 0x14 || word(ui) != 0xa5a674 || word(manager) != 0xa4795c) return LayoutMismatch;
    if (*reinterpret_cast<const BYTE*>(ui + 0xe448) != rowIndex) return WrongSkill;
    if (*reinterpret_cast<const BYTE*>(manager + 16) != 5) return LayoutMismatch;
    const DWORD row = word(manager + 12) + rowIndex * 16;
    if (word(row) != 0xa477d8 || *reinterpret_cast<const BYTE*>(row + 8) != 10 || word(row + 12) != 1) return LayoutMismatch;
    const DWORD item = word(word(row + 4) + slotIndex * 4);
    if (!item || word(item) != 0xa45cbc) return WrongSkill;
    constexpr char speed[] = "\xd3\xf1\xea\xee\xf0\xe5\xed\xe8\xe5";
    if (!named(item + 16, speed)) return WrongSkill;
    const DWORD skill = word(item + 0x248), definition = word(skill + 16);
    if (word(skill) != 0xa425ec || !named(definition + 0x50, speed)
        || *reinterpret_cast<const BYTE*>(skill + 0x18) != 1
        || word(item + 8) != word(skill + 4) || word(item + 12) != word(skill + 8)
        || (word(skill + 8) & 0xffff0000) != 0xf0000000
        || word(ui + 0x330 + rowIndex * 0x2cc8 + slotIndex * 0x444 + 0x5c)
           != ((word(skill + 8) & 0xffff) | 0x8000)) return WrongSkill;
    const float radius = *reinterpret_cast<const float*>(definition + 0x208);
    if (!std::isfinite(radius) || radius <= 0 || radius > 1000) return WrongSkill;
    double distanceSquared = 0;
    for (DWORD offset = 0x50; offset < 0x5c; offset += 4) {
        const float a = *reinterpret_cast<const float*>(avatar + offset);
        const float b = *reinterpret_cast<const float*>(target + offset);
        if (!std::isfinite(a) || !std::isfinite(b) || fabs(a) > 1e7 || fabs(b) > 1e7) return OutOfRange;
        const double difference = static_cast<double>(a) - b;
        distanceSquared += difference * difference;
    }
    if (distanceSquared > static_cast<double>(radius) * radius) return OutOfRange;
    const DWORD buffState = checkTargetBuff(request, word(skill + 8));
    if (buffState != Validated) return buffState;
    if (word(0x23db090 + 0xfc) || word(0x23db090 + 0x130)) return Busy;
    *managerOut = manager; *skillOut = skill;
    return Validated;
}
static void perform(Action* request) {
    DWORD manager = 0, skill = 0;
    __try {
        request->result = validate(request, &manager, &skill);
    } __except (EXCEPTION_EXECUTE_HANDLER) { request->result = ReadFault; }
    if (request->result != Validated || request->execute != 1) return;
    if (static_cast<LONG>(GetTickCount() - request->deadline) >= 0) { request->result = Expired; return; }
    // Same skill+target method called by the client's targeting handler at
    // 0x523134. No fake key, mouse move, foreground API or target pointer write.
    __try {
        request->invoked = 1;
        using Invoke = void (__thiscall*)(void*, void*, void*);
        reinterpret_cast<Invoke>(0x496f80)(reinterpret_cast<void*>(manager),
            reinterpret_cast<void*>(skill), reinterpret_cast<void*>(request->target));
        request->result = InvokedUnconfirmed; // Never report server success here.
    } __except (EXCEPTION_EXECUTE_HANDLER) { request->result = CallFault; }
}
extern "C" __declspec(dllexport) LRESULT CALLBACK ActionHook(int code, WPARAM wp, LPARAM lp) {
    if (code == HC_ACTION && wp == PM_REMOVE) {
        const MSG* message = reinterpret_cast<const MSG*>(lp);
        static const UINT actionMessage = RegisterWindowMessageW(kActionMessage);
        if (actionMessage && message && message->message == actionMessage) {
            wchar_t name[96];
            actionMappingName(name, GetCurrentProcessId(), static_cast<DWORD>(message->wParam));
            HANDLE mapping = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, name);
            if (mapping) {
                auto request = static_cast<Action*>(MapViewOfFile(mapping, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, sizeof(Action)));
                if (request) {
                    if (request->magic == kActionMagic && request->pid == GetCurrentProcessId()
                        && request->tid == GetCurrentThreadId() && request->cookie == message->wParam
                        && request->execute <= 1 && memchr(request->targetName, 0, 32)
                        && memchr(request->casterName, 0, 32)
                        && InterlockedCompareExchange(&request->phase, 1, 0) == 0) {
                        request->callbackPid = GetCurrentProcessId();
                        request->callbackTid = GetCurrentThreadId();
                        perform(request);
                        InterlockedExchange(&request->phase, 2);
                    }
                    UnmapViewOfFile(request);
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
