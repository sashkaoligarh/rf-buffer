// Experimental single action. Never compiled into RFBufferProbe32.dll.
#include "action.h"
#include "action_fingerprints.h"
#include "effect_fingerprints.h"
#include "buff_catalog.h"
#include "readiness_fingerprints.h"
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
static DWORD checkCastReadiness(DWORD avatar) {
    if (!readinessFingerprintsMatch()) return LayoutMismatch;
    // Mirror the client's live gates, without invoking a game method. The
    // queued-input flags alone do not cover network/animation readiness.
    const DWORD flags = word(avatar + 0x74);
    if (word(0x23db090 + 0xf8) || word(0x23db090 + 0xfc)
        || word(0x23db090 + 0x130) || word(0xb40638)
        || (flags & 0x200000) || !(flags & 0x8000)) return Busy;
    // 0x410B20 uses timeGetTime, not our transport's GetTickCount deadline.
    // The clock is resolved and checked each time; never bind a module address.
    const auto clock = GetProcAddress(GetModuleHandleW(L"winmm.dll"), "timeGetTime");
    if (!clock || word(0xa415ec) != reinterpret_cast<DWORD>(clock)) return LayoutMismatch;
    if (word(0xb3eb1c) & 1) {
        const DWORD delay = word(0xb3eb18);
        if (delay > 60000) return LayoutMismatch;
        const DWORD offset = *reinterpret_cast<const BYTE*>(avatar + 0x58f4) == 4 ? 0x58e4 : 0x58e8;
        const DWORD last = word(avatar + offset);
        const DWORD now = reinterpret_cast<DWORD (WINAPI*)()>(clock)();
        // Conservative for repeating the same ability; for another ability
        // this is the client's own shared gate. Unsigned subtraction wraps.
        if (now - last < delay) return ClientCooldown;
    }
    return Validated;
}
static bool locationMatches(HANDLE process, const char* expected) {
    if (!locationFingerprintsMatch(process)) return false;
    DWORD manager = 0, again = 0;
    BYTE header[12], after[12], row[36], rowAfter[36];
    if (!expected[0] || !readGame(process, 0x233b5e4, &manager, sizeof(manager))
        || manager < 0x10000 || manager > 0xfffffff0 || manager % 4
        || !readGame(process, manager + 4, header, sizeof(header))) return false;
    const DWORD table = field(header, 0), count = field(header, 4), index = field(header, 8);
    if (count > 256 || index >= count || table < 0x10000 || table % 4
        || table > 0xffffffff - count * 0x1cc
        || !readGame(process, table + index * 0x1cc, row, sizeof(row))
        || field(row, 0) != index || !memchr(row + 4, 0, 32)
        || strcmp(reinterpret_cast<const char*>(row + 4), expected)) return false;
    return readGame(process, 0x233b5e4, &again, sizeof(again)) && again == manager
        && readGame(process, manager + 4, after, sizeof(after)) && !memcmp(header, after, sizeof(header))
        && readGame(process, table + index * 0x1cc, rowAfter, sizeof(rowAfter)) && !memcmp(row, rowAfter, sizeof(row));
}
static DWORD checkBuff(DWORD actor, const BuffSpec& buff, HANDLE process = nullptr) {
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
        if (field(record, 8) == buff.code && record[0x18] == buff.kind) {
            const DWORD definition = field(record, 0x10);
            if (definition < 0x10000 || definition > 0xffffff80 || definition % 4) return LayoutMismatch;
            char name[32];
            if (!readGame(process, definition + 0x50, name, sizeof(name))) return TargetStateUnavailable;
            if (!memchr(name, 0, sizeof(name)) || strcmp(name, buff.name)) return LayoutMismatch;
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
static DWORD checkRecipientClient(HANDLE process, const Action* request, const BuffSpec& buff) {
    DWORD avatar = 0, again = 0;
    BYTE header[0x30], after[0x30];
    if (!effectFingerprintsMatch(process) || !locationMatches(process, request->mapCode)
        || !readGame(process, 0x233b5f8, &avatar, sizeof(avatar))
        || avatar != request->buffAvatar || avatar < 0x10000 || avatar > 0xffffa000 || avatar % 4
        || !readGame(process, avatar, header, sizeof(header))) return TargetStateUnavailable;
    if (field(header, 0) != 0xa41e4c || field(header, 8) != request->targetId
        || !memchr(header + 16, 0, 32) || strcmp(reinterpret_cast<const char*>(header + 16), request->targetName))
        return TargetStateUnavailable;
    const DWORD result = checkBuff(avatar, buff, process);
    if (!readGame(process, 0x233b5f8, &again, sizeof(again)) || again != avatar
        || !readGame(process, avatar, after, sizeof(after)) || memcmp(header, after, sizeof(header))
        || !locationMatches(process, request->mapCode))
        return TargetStateUnavailable;
    return result == LayoutMismatch ? TargetStateUnavailable : result;
}
static DWORD checkTargetBuff(const Action* request, const BuffSpec& buff) {
    if (!request->buffPid && !request->buffAvatar) {
        // Foreign APPLIED_SF can retain Speed after death/respawn. Validate the
        // readable layout, but only the recipient's own client may veto a new
        // explicit request on the basis that Speed is already active.
        const DWORD result = checkBuff(request->target, buff);
        return result == AlreadyBuffed ? Validated : result;
    }
    if (!request->buffPid || !request->buffAvatar || request->buffPid == GetCurrentProcessId())
        return TargetStateUnavailable;
    HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, FALSE, request->buffPid);
    if (!process) return TargetStateUnavailable;
    const DWORD result = checkRecipientClient(process, request, buff);
    CloseHandle(process);
    return result;
}
static DWORD resolveOwnedBuff(const Action* request, const BuffSpec& buff, DWORD* output) {
    if (!spellbookFingerprintsMatch()) return LayoutMismatch;
    if (!request->buffSkill) return WrongSkill;
    const DWORD index = buff.kind == 1 ? 3 : 7;
    const DWORD manager = word(0x23db094 + index * 4);
    const BYTE rowCount = buff.kind == 1 ? 6 : 7;
    if (!manager || word(manager) != (buff.kind == 1 ? 0xa46c7cU : 0xa46e94U)
        || *reinterpret_cast<const BYTE*>(manager + 16) != rowCount) return LayoutMismatch;
    const DWORD rows = word(manager + 12);
    unsigned matches = 0;
    for (BYTE rowIndex = 0; rowIndex < rowCount; ++rowIndex) {
        const DWORD row = rows + rowIndex * 16;
        if (word(row) != 0xa477d8 || *reinterpret_cast<const BYTE*>(row + 8) != 20
            || word(row + 12) != 1) return LayoutMismatch;
        const DWORD items = word(row + 4);
        for (BYTE slot = 0; slot < 20; ++slot) {
            const DWORD item = word(items + slot * 4);
            if (!item) continue;
            if (word(item) != 0xa45cbc) return LayoutMismatch;
            const DWORD skill = word(item + 0x248);
            if (word(skill) != 0xa425ec || word(item + 8) != word(skill + 4)
                || word(item + 12) != word(skill + 8)) return LayoutMismatch;
            if (word(skill + 8) != buff.code || *reinterpret_cast<const BYTE*>(skill + 0x18) != buff.kind) continue;
            if (skill != request->buffSkill || !named(item + 16, buff.name)
                || !named(word(skill + 16) + 0x50, buff.name)) return WrongSkill;
            static const BYTE recipientFlags[5] = {0, 1, 0, 0, 0};
            if (memcmp(reinterpret_cast<const void*>(word(skill + 16) + 0x1cd), recipientFlags, 5))
                return WrongSkill;
            if (buff.kind == 1) {
                const BYTE baseLevel = *reinterpret_cast<const BYTE*>(skill + 0x20);
                const BYTE bonus = *reinterpret_cast<const BYTE*>(skill + 0x21);
                if (baseLevel > 7 || static_cast<BYTE>(baseLevel + bonus) == 0) return WrongSkill;
            }
            *output = skill;
            ++matches;
        }
    }
    return matches == 1 ? Validated : WrongSkill;
}
static DWORD validate(const Action* request, DWORD* managerOut, DWORD* skillOut) {
    if (static_cast<LONG>(GetTickCount() - request->deadline) >= 0) return Expired;
    const BuffSpec* buff = buffSpec(request->buffId);
    if (!buff || request->bindingMode > 1) return WrongSkill;
    if ((request->bindingMode == 0 && buff->id != 1)
        || (request->bindingMode == 1 && !request->buffSkill)) return WrongSkill;
    if (request->hotbarRow < 1 || request->hotbarRow > 5
        || request->hotbarSlot < 1 || request->hotbarSlot > 10) return WrongSkill;
    const DWORD rowIndex = request->hotbarRow - 1, slotIndex = request->hotbarSlot - 1;
    if (!actionFingerprintsMatch() || !effectFingerprintsMatch()) return LayoutMismatch;
    const DWORD avatar = word(0x233b5f8);
    if (!avatar || avatar != request->avatar || word(avatar) != 0xa41e4c
        || word(avatar + 8) != request->avatarId || !request->casterName[0]
        || !named(avatar + 16, request->casterName)) return WrongCharacter;
    if (!locationMatches(nullptr, request->mapCode)) return WrongCharacter;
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
    const DWORD manager = word(0x23db0ac);
    if (!manager || word(manager) != 0xa4795c) return LayoutMismatch;
    DWORD skill = 0;
    if (request->bindingMode == 1) {
        const DWORD resolved = resolveOwnedBuff(request, *buff, &skill);
        if (resolved != Validated) return resolved;
    } else {
        if (buff->id != 1) return WrongSkill;
        const DWORD ui = word(0x233b680);
        if (ui != manager + 0x14 || word(ui) != 0xa5a674) return LayoutMismatch;
        if (*reinterpret_cast<const BYTE*>(ui + 0xe448) != rowIndex) return WrongSkill;
        if (*reinterpret_cast<const BYTE*>(manager + 16) != 5) return LayoutMismatch;
        const DWORD row = word(manager + 12) + rowIndex * 16;
        if (word(row) != 0xa477d8 || *reinterpret_cast<const BYTE*>(row + 8) != 10 || word(row + 12) != 1) return LayoutMismatch;
        const DWORD item = word(word(row + 4) + slotIndex * 4);
        if (!item || word(item) != 0xa45cbc || !named(item + 16, buff->name)) return WrongSkill;
        skill = word(item + 0x248);
        const DWORD definition = word(skill + 16);
        if (word(skill) != 0xa425ec || !named(definition + 0x50, buff->name)
            || *reinterpret_cast<const BYTE*>(skill + 0x18) != buff->kind
            || word(skill + 8) != buff->code
            || word(item + 8) != word(skill + 4) || word(item + 12) != word(skill + 8)
            || word(ui + 0x330 + rowIndex * 0x2cc8 + slotIndex * 0x444 + 0x5c)
               != ((word(skill + 8) & 0xffff) | 0x8000)) return WrongSkill;
    }
    const DWORD definition = word(skill + 16);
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
    const DWORD buffState = checkTargetBuff(request, *buff);
    if (buffState != Validated) return buffState;
    const DWORD readiness = checkCastReadiness(avatar);
    if (readiness != Validated) return readiness;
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
                        && memchr(request->mapCode, 0, 32)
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
