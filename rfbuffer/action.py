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
}


class Action(ctypes.LittleEndianStructure):
    _fields_ = [(name, ctypes.c_uint32) for name in (
        "magic", "pid", "tid", "cookie", "deadline", "execute",
        "avatar", "avatarId", "target", "targetId",
        "buffPid", "buffAvatar",
        "hotbarRow", "hotbarSlot",
    )] + [("targetName", ctypes.c_char * 32), ("casterName", ctypes.c_char * 32), ("phase", ctypes.c_int32)] + [
        (name, ctypes.c_uint32) for name in (
            "result", "callbackPid", "callbackTid", "invoked",
        )
    ]


def prepare(source, target_name):
    sample = source.read()
    if sample.identity[2].casefold() != source.character.casefold():
        raise ValueError("Selected caster identity changed")
    matches = [o.player for o in sample.observations
               if o.player.name.casefold() == target_name.casefold()]
    if len(matches) != 1:
        raise ValueError("Target is absent or ambiguous")
    target = matches[0]
    if target.guild.casefold() not in ("espada", "espadaa"):
        raise ValueError("Target is not Espada/Espadaa")
    if target.speed_buff is None:
        raise ValueError("Target's active effects are not readable")
    slot = sample.hotbar
    if (not slot or not slot.is_speed or slot.selected_row != source.hotbar_row
            or (slot.row, slot.slot) != (source.hotbar_row, source.hotbar_slot)):
        raise ValueError(f"Ускорение не найдено в активной строке {source.hotbar_row}, ячейке {source.hotbar_slot}")
    distance = target.distance(sample.origin)
    if not slot.range_hint or not math.isfinite(distance) or distance > slot.range_hint:
        raise ValueError("Target is outside the definition range hint")
    request = Action()
    request.hotbarRow, request.hotbarSlot = slot.row, slot.slot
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
    return request, {
        "character": sample.identity[2], "target": target.name,
        "guild": target.guild, "skill": slot.name, "row": slot.row, "slot": slot.slot,
        "speed_buff_present": target.speed_buff,
        "speed_buff_source": target.buff_source,
        "effect_baseline": {"source": target.buff_source, "actor_id": target.actor_id, "actor": target.actor,
                            "present": target.speed_buff, "revision": target.buff_revision},
        "distance_world_units": round(distance, 2), "range_hint": slot.range_hint,
        "cast_confirmed": False,
    }


def dispatch(window, request, *, execute=False, expired=False):
    """Low-level IPC; production callers must first use prepare on their Source.

    Also used with our disposable helper in tools/check_action.py. The native
    module validates the identity/layout again in the destination window thread.
    """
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
    request.magic, request.pid, request.tid = 0x52464135, pid.value, tid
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
        run = subprocess.run(
            [str(action_directory() / "RFBufferAction32.exe"), "--mapping", str(window.handle), str(request.cookie)],
            timeout=8, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
        response = Action.from_buffer_copy(ctypes.string_at(view, ctypes.sizeof(Action)))
        return {
            "transport_returncode": run.returncode,
            "phase": response.phase,
            "result": RESULTS.get(response.result, "unknown"),
            "invoked": bool(response.invoked), "cast_confirmed": False,
            "callback_matches": response.callbackPid == pid.value and response.callbackTid == tid,
            "foreground_unchanged": api.GetForegroundWindow() == foreground,
            "caster_was_foreground": foreground == window.handle,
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

    def attempt(self, name):
        if not self.enabled:
            raise RuntimeError("Executor is disabled after a fault")
        now = time.monotonic()
        self.submitted = {n: t for n, t in self.submitted.items() if now - t < self.repeat_interval}
        if now < self.ready_at or name.casefold() in self.submitted:
            return {"target": name, "result": "attempt_rate_limited", "invoked": False, "cast_confirmed": False}
        self.ready_at = now + self.cast_interval
        try:
            request, plan = prepare(self.source, name)
        except (OSError, ValueError, RuntimeError) as error:
            self.last_result = {"target": name, "result": "preflight_rejected",
                                "error": str(error), "invoked": False, "cast_confirmed": False}
            return self.last_result
        if plan.get("speed_buff_present") is True and plan.get("speed_buff_source") == "target_client":
            self.last_result = {**plan, "result": "already_buffed", "invoked": False}
            return self.last_result
        try:
            result = dispatch(self.source.window, request, execute=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            self.enabled = False
            self.submitted[name.casefold()] = time.monotonic()
            self.last_result = {**plan, "result": "transport_uncertain", "invoked": None,
                                "error": str(error), "cast_confirmed": False}
            return self.last_result
        if (result["transport_returncode"] != 0 or result["phase"] != 2
            or not result["callback_matches"] or not result["foreground_unchanged"]
            or result["result"] in ("read_fault", "call_fault", "layout_mismatch", "unknown", "pending")):
            self.enabled = False
        if result["invoked"] or not self.enabled:
            self.submitted[name.casefold()] = time.monotonic()
        self.last_result = {**plan, **result, "attempted_at": datetime.now(UTC).isoformat()}
        return self.last_result
