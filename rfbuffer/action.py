"""One-shot executor used by the opt-in background buffer.

The ping-only DLL remains separate. 'Invoked' is never a buff confirmation.
"""

import ctypes
from ctypes import wintypes as W
import math
from pathlib import Path
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime

from .client import u32
from .buffs import BY_ID, request_key
from .transport import NativeTransport
from .windows import user32, window_process_id

ROOT = Path(__file__).resolve().parents[1]


def action_directory():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "action"
    return ROOT / "out/action"


RESULTS = {
    0: "pending", 1: "validated_only", 2: "invoked_unconfirmed",
    10: "wrong_character", 11: "wrong_target", 12: "wrong_guild",
    13: "wrong_skill", 14: "out_of_range", 15: "busy",
    16: "layout_mismatch", 17: "expired", 18: "read_fault", 19: "call_fault",
    20: "already_buffed",
    21: "target_state_unavailable",
    22: "client_cooldown",
}

# Completed refusals for which native guarantees the gameplay method was not
# entered. A foreground change during such a refusal cannot be caused by a cast.
SAFE_REFUSALS = frozenset({
    "wrong_character", "wrong_target", "wrong_guild", "wrong_skill",
    "out_of_range", "busy", "expired", "already_buffed", "target_state_unavailable", "client_cooldown",
})


class Action(ctypes.LittleEndianStructure):
    _fields_ = [(name, ctypes.c_uint32) for name in (
        "magic", "pid", "tid", "cookie", "deadline", "execute",
        "avatar", "avatarId", "target", "targetId",
        "buffPid", "buffAvatar",
        "hotbarRow", "hotbarSlot",
        "buffId", "bindingMode", "buffSkill",
    )] + [("targetName", ctypes.c_char * 32), ("casterName", ctypes.c_char * 32),
          ("mapCode", ctypes.c_char * 32), ("phase", ctypes.c_int32)] + [
        (name, ctypes.c_uint32) for name in (
            "result", "callbackPid", "callbackTid", "invoked",
        )
    ]


def prepare(source, target_name, buff_id="speed"):
    buff = BY_ID[buff_id]
    sample = source.read()
    if sample.identity[2].casefold() != source.character.casefold():
        raise ValueError("Selected caster identity changed")
    matches = [o.player for o in sample.observations
               if o.player.name.casefold() == target_name.casefold()]
    if len(matches) != 1:
        raise ValueError("Target is absent or ambiguous")
    target = matches[0].for_buff(buff_id)
    if target.guild.casefold() not in ("espada", "espadaa"):
        raise ValueError("Target is not Espada/Espadaa")
    if target.speed_buff is None:
        raise ValueError("Target's active effects are not readable")
    book = getattr(source, "binding_mode", "hotbar") == "spellbook"
    slot = sample.hotbar
    ability = (sample.skills or {}).get(buff_id) if book else None
    if book:
        if ability is None or ability.level == 0:
            raise ValueError(f"{buff.name}: умение не найдено у выбранного персонажа")
        radius = ability.range_hint
    else:
        if (buff_id != "speed" or not slot or not slot.is_speed or slot.selected_row != source.hotbar_row
                or (slot.row, slot.slot) != (source.hotbar_row, source.hotbar_slot)):
            raise ValueError(f"Ускорение не найдено в активной строке {source.hotbar_row}, ячейке {source.hotbar_slot}")
        radius = slot.range_hint
    distance = target.distance(sample.origin)
    if not radius or not math.isfinite(distance) or distance > radius:
        raise ValueError("Target is outside the definition range hint")
    request = Action()
    request.hotbarRow, request.hotbarSlot = source.hotbar_row, source.hotbar_slot
    request.buffId, request.bindingMode = buff.native_id, int(book)
    request.buffSkill = ability.skill if ability else 0
    request.avatar = sample.identity[1]
    request.avatarId = u32(source.reader, request.avatar + 8)
    request.target, request.targetId = target.actor, target.actor_id
    if target.buff_source == "target_client":
        if not target.buff_pid or not target.buff_avatar:
            raise ValueError("Recipient effect identity is unavailable")
        request.buffPid, request.buffAvatar = target.buff_pid, target.buff_avatar
    encoded_name = target.name.encode("cp1251")
    if not 0 < len(encoded_name) < 32 or b"\0" in encoded_name:
        raise ValueError("Invalid target name")
    request.targetName = encoded_name
    caster = sample.identity[2].encode("cp1251")
    if not 0 < len(caster) < 32 or b"\0" in caster:
        raise ValueError("Invalid caster name")
    request.casterName = caster
    map_code = sample.identity[-1].encode("ascii")
    if not 0 < len(map_code) < 32 or b"\0" in map_code:
        raise ValueError("Invalid caster map")
    request.mapCode = map_code
    return request, {
        "character": sample.identity[2], "target": target.name,
        "guild": target.guild, "skill": buff.name, "buff_id": buff_id,
        "binding_mode": "spellbook" if book else "hotbar",
        "row": None if book else slot.row, "slot": None if book else slot.slot,
        "speed_buff_present": target.speed_buff,
        "speed_buff_source": target.buff_source,
        "effect_baseline": {"source": target.buff_source, "actor_id": target.actor_id, "actor": target.actor,
                            "present": target.speed_buff, "revision": target.buff_revision},
        "distance_world_units": round(distance, 2), "range_hint": radius,
        "cast_confirmed": False,
    }


def dispatch(window, request, *, execute=False, expired=False, transport=None):
    """Low-level IPC; production callers must first use prepare on their Source.

    Also used with our disposable helper in tools/check_action.py. The native
    module validates the identity/layout again in the destination window thread.
    """
    if transport is not None:
        transport.start()
        if transport.error:
            raise RuntimeError(transport.error)
        if not transport.ready:
            return {"result": "loader_starting", "invoked": False, "cast_confirmed": False}
    api = user32()
    api.GetForegroundWindow.argtypes, api.GetForegroundWindow.restype = [], W.HWND
    api.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    api.GetWindowThreadProcessId.restype = W.DWORD
    pid = W.DWORD()
    tid = api.GetWindowThreadProcessId(window.handle, ctypes.byref(pid))
    if not tid or pid.value != window.pid or window_process_id(window.handle) != pid.value:
        raise ValueError("Window changed before action")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetTickCount.argtypes, kernel.GetTickCount.restype = [], W.DWORD
    kernel.CreateFileMappingW.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR]
    kernel.CreateFileMappingW.restype = W.HANDLE
    kernel.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, ctypes.c_size_t]
    kernel.MapViewOfFile.restype = ctypes.c_void_p
    kernel.UnmapViewOfFile.argtypes, kernel.UnmapViewOfFile.restype = [ctypes.c_void_p], W.BOOL
    kernel.CloseHandle.argtypes, kernel.CloseHandle.restype = [W.HANDLE], W.BOOL
    # Never retry an ambiguous attempt or reuse a request nonce.
    request.magic, request.pid, request.tid = 0x52464136, pid.value, tid
    request.cookie = secrets.randbelow(0xFFFFFFFE) + 1
    request.execute = int(execute)
    request.phase = request.result = request.invoked = 0
    request.deadline = (kernel.GetTickCount() + (-1 if expired else 2000)) & 0xFFFFFFFF
    name = f"Local\\RFBufferAction-{pid.value}-{request.cookie:08x}"
    mapping = kernel.CreateFileMappingW(W.HANDLE(-1), None, 4, 0, ctypes.sizeof(Action), name)
    mapping_error = ctypes.get_last_error()
    if not mapping:
        raise ctypes.WinError(mapping_error)
    view = None
    try:
        if mapping_error == 183:
            raise RuntimeError("IPC name collision")
        view = kernel.MapViewOfFile(mapping, 6, 0, 0, ctypes.sizeof(Action))
        if not view:
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(view, ctypes.byref(request), ctypes.sizeof(Action))
        foreground = api.GetForegroundWindow()
        dispatch_started = time.perf_counter()
        if transport is not None:
            returncode = transport.invoke(window.handle, request.cookie)
            loader_start_seconds = transport.start_seconds
        else:
            with subprocess.Popen(
                [str(action_directory() / "RFBufferAction32.exe"), "--mapping", str(window.handle), str(request.cookie)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ) as loader:
                loader_start_seconds = time.perf_counter() - dispatch_started
                try:
                    loader.communicate(timeout=8)
                except subprocess.TimeoutExpired:
                    # Killing the loader cannot establish whether its callback ran.
                    loader.kill()
                    loader.communicate()
                    raise
                except BaseException:
                    loader.kill()
                    raise
            returncode = loader.returncode
        response = Action.from_buffer_copy(ctypes.string_at(view, ctypes.sizeof(Action)))
        foreground_after = api.GetForegroundWindow()
        return {
            "transport_returncode": returncode,
            "phase": response.phase,
            "result": RESULTS.get(response.result, "unknown"),
            "invoked": bool(response.invoked), "cast_confirmed": False,
            "callback_matches": response.callbackPid == pid.value and response.callbackTid == tid,
            "foreground_unchanged": foreground_after == foreground,
            "caster_was_foreground": foreground == window.handle,
            "caster_is_foreground": foreground_after == window.handle,
            "dispatch_seconds": round(time.perf_counter() - dispatch_started, 3),
            "loader_start_seconds": round(loader_start_seconds, 3),
            "loader_reused": transport is not None,
        }
    finally:
        if view:
            kernel.UnmapViewOfFile(view)
        kernel.CloseHandle(mapping)


class Executor:
    """Serialize calls in the monitor loop; stop after ambiguous/faulted calls."""

    def __init__(self, source, repeat_interval=1.0, cast_interval=1.0):
        self.source = source
        self.enabled = True
        self.last_result = None
        self.repeat_interval, self.cast_interval = repeat_interval, cast_interval
        self.submitted = {}
        self.ready_at = 0
        self.transport = NativeTransport([str(action_directory() / "RFBufferAction32.exe"), "--serve"])

    def warmup(self):
        self.transport.start()

    @property
    def ready(self):
        return self.transport.ready

    def poll(self):
        self.transport.poll()
        if self.enabled and self.transport.error:
            self.enabled = False
            self.last_result = {"result": "loader_unavailable", "invoked": False,
                                "cast_confirmed": False, "error": self.transport.error,
                                "executor_stop_reason": self.transport.error}

    def close(self):
        self.transport.close()

    def attempt(self, name, buff_id="speed"):
        if not self.enabled:
            raise RuntimeError("Executor is disabled after a fault")
        now = time.monotonic()
        key = request_key(name, buff_id)
        self.submitted = {n: t for n, t in self.submitted.items() if now - t < self.repeat_interval}
        if now < self.ready_at or key in self.submitted:
            return {"target": name, "result": "attempt_rate_limited", "invoked": False, "cast_confirmed": False}
        self.ready_at = now + self.cast_interval
        try:
            request, plan = prepare(self.source, name) if buff_id == "speed" else prepare(self.source, name, buff_id)
        except (OSError, ValueError, RuntimeError) as error:
            self.last_result = {"target": name, "result": "preflight_rejected",
                                "error": str(error), "invoked": False, "cast_confirmed": False}
            return self.last_result
        if plan.get("speed_buff_present") is True and plan.get("speed_buff_source") == "target_client":
            self.last_result = {**plan, "result": "already_buffed", "invoked": False}
            return self.last_result
        try:
            result = dispatch(self.source.window, request, execute=True, transport=self.transport)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            self.enabled = False
            self.submitted[key] = time.monotonic()
            self.last_result = {**plan, "result": "transport_uncertain", "invoked": None,
                                "error": str(error), "cast_confirmed": False}
            return self.last_result
        if result["result"] == "loader_starting":
            self.last_result = {**plan, **result}
            return self.last_result
        stop_reasons = []
        if result["transport_returncode"] != 0 or result["phase"] != 2 or not result["callback_matches"]:
            stop_reasons.append("Native callback or transport could not be verified")
        if result["result"] in ("read_fault", "call_fault", "layout_mismatch", "unknown", "pending"):
            stop_reasons.append("Native fault: " + result["result"])
        safe_refusal = result["invoked"] is False and result["result"] in SAFE_REFUSALS
        # A switch between other windows does not indicate that our background
        # caster took focus. Missing endpoint evidence keeps the older fail-closed
        # behavior; no transport/fault check is bypassed by this distinction.
        other_windows = (result.get("caster_was_foreground") is False
                         and result.get("caster_is_foreground") is False)
        if not result["foreground_unchanged"] and not safe_refusal and not other_windows:
            stop_reasons.append("Foreground changed during a possible gameplay call")
        if stop_reasons:
            self.enabled = False
        if result["invoked"] or not self.enabled:
            self.submitted[key] = time.monotonic()
        self.last_result = {**plan, **result, "attempted_at": datetime.now(UTC).isoformat()}
        if stop_reasons:
            self.last_result["executor_stop_reason"] = "; ".join(stop_reasons)
        return self.last_result
