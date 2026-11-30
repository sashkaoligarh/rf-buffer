"""Window discovery only; never activates windows or moves the system cursor."""

import ctypes
import hashlib
import sys
from ctypes import wintypes as W
from dataclasses import dataclass


class MonitorLock:
    """One monitor per character and Windows session; OS releases on exit."""

    def __init__(self, character, namespace="Monitor"):
        self.name = (
            f"Local\\RFBuffer.{namespace}."
            + hashlib.sha256(character.casefold().encode("utf-8")).hexdigest()
        )
        self.handle = None

    def is_running(self):
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenMutexW.argtypes, api.OpenMutexW.restype = [W.DWORD, W.BOOL, W.LPCWSTR], W.HANDLE
        api.CloseHandle.argtypes, api.CloseHandle.restype = [W.HANDLE], W.BOOL
        handle = api.OpenMutexW(0x100000, False, self.name)
        if handle:
            api.CloseHandle(handle)
            return True
        error = ctypes.get_last_error()
        if error != 2:
            raise ctypes.WinError(error)
        return False

    def __enter__(self):
        if sys.platform != "win32":
            raise RuntimeError("Run the monitor with Windows Python")
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateMutexW.argtypes = [ctypes.c_void_p, W.BOOL, W.LPCWSTR]
        self.api.CreateMutexW.restype = W.HANDLE
        self.api.CloseHandle.argtypes = [W.HANDLE]
        self.api.CloseHandle.restype = W.BOOL
        self.handle = self.api.CreateMutexW(None, False, self.name)
        error = ctypes.get_last_error()
        if not self.handle:
            raise ctypes.WinError(error)
        if error == 183:  # ERROR_ALREADY_EXISTS
            self.__exit__()
            raise RuntimeError("Монитор для этого персонажа уже запущен.")
        return self

    def __exit__(self, *_):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class StopEvent:
    """Named manual-reset event: stop only our buffer, without sending input."""

    def __init__(self, character):
        self.name = "Local\\RFBuffer.Stop." + hashlib.sha256(character.casefold().encode("utf-8")).hexdigest()
        self.handle = None
        if sys.platform != "win32":
            raise RuntimeError("Run with Windows Python")
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, args, result in (
            ("CreateEventW", [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR], W.HANDLE),
            ("OpenEventW", [W.DWORD, W.BOOL, W.LPCWSTR], W.HANDLE),
            ("SetEvent", [W.HANDLE], W.BOOL),
            ("ResetEvent", [W.HANDLE], W.BOOL),
            ("WaitForSingleObject", [W.HANDLE, W.DWORD], W.DWORD),
            ("CloseHandle", [W.HANDLE], W.BOOL),
        ):
            function = getattr(self.api, name)
            function.argtypes, function.restype = args, result

    def __enter__(self):
        self.handle = self.api.CreateEventW(None, True, False, self.name)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        # Caller already owns MonitorLock, so no other live buffer can be reset.
        if not self.api.ResetEvent(self.handle):
            error = ctypes.get_last_error()
            self.__exit__()
            raise ctypes.WinError(error)
        return self

    def __exit__(self, *_):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None

    def is_set(self):
        result = self.api.WaitForSingleObject(self.handle, 0)
        if result == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        return result == 0

    def signal(self):
        handle = self.api.OpenEventW(2, False, self.name)  # EVENT_MODIFY_STATE
        if not handle:
            error = ctypes.get_last_error()
            if error == 2:
                return False
            raise ctypes.WinError(error)
        try:
            if not self.api.SetEvent(handle):
                raise ctypes.WinError(ctypes.get_last_error())
            return True
        finally:
            self.api.CloseHandle(handle)


@dataclass(frozen=True)
class Window:
    handle: int
    pid: int


def user32():
    if sys.platform != "win32":
        raise RuntimeError("Run the monitor with Windows Python")
    return ctypes.WinDLL("user32", use_last_error=True)


def window_process_id(handle):
    api = user32()
    api.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    api.GetWindowThreadProcessId.restype = W.DWORD
    pid = W.DWORD()
    if not api.GetWindowThreadProcessId(handle, ctypes.byref(pid)):
        raise ctypes.WinError(ctypes.get_last_error())
    return pid.value


def game_windows():
    api = user32()
    callback = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    api.EnumWindows.argtypes = [callback, W.LPARAM]
    api.EnumWindows.restype = W.BOOL
    api.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    api.GetWindowTextW.restype = ctypes.c_int
    result = []

    @callback
    def visit(handle, _):
        name = ctypes.create_unicode_buffer(256)
        api.GetWindowTextW(handle, name, len(name))
        if name.value.casefold() == "rf online":
            result.append(Window(handle, window_process_id(handle)))
        return True

    if not api.EnumWindows(visit, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return result


def process_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes, api.OpenProcess.restype = [W.DWORD, W.BOOL, W.DWORD], W.HANDLE
    api.GetExitCodeProcess.argtypes, api.GetExitCodeProcess.restype = [W.HANDLE, ctypes.POINTER(W.DWORD)], W.BOOL
    api.CloseHandle.argtypes, api.CloseHandle.restype = [W.HANDLE], W.BOOL
    handle = api.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = W.DWORD()
        return bool(api.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        api.CloseHandle(handle)
