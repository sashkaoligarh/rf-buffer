"""Read-only state for verified Cerberus client builds. No hooks or writes."""

import ctypes
import hashlib
import math
import struct
import sys
import time
from ctypes import wintypes as W
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .windows import window_process_id


class ClientReader:
    def __init__(self, pid, client_dir=None):
        if sys.platform != "win32":
            raise RuntimeError("Run using Windows Python")
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "OpenProcess": ([W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
            "CloseHandle": ([W.HANDLE], W.BOOL),
            "QueryFullProcessImageNameW": (
                [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)],
                W.BOOL,
            ),
            "ReadProcessMemory": (
                [
                    W.HANDLE,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_size_t,
                    ctypes.POINTER(ctypes.c_size_t),
                ],
                W.BOOL,
            ),
        }
        for name, (args, result) in signatures.items():
            function = getattr(self.api, name)
            function.argtypes, function.restype = args, result
        self.handle = self.api.OpenProcess(
            0x1010, False, pid
        )  # QUERY_LIMITED | VM_READ
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            path = ctypes.create_unicode_buffer(32768)
            count = W.DWORD(len(path))
            if not self.api.QueryFullProcessImageNameW(
                self.handle, 0, path, ctypes.byref(count)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            self.path = Path(path.value)
            if (
                client_dir is not None
                and self.path.parent.resolve() != Path(client_dir).resolve()
            ) or self.path.name.lower() not in (
                "rf_online.bin",
                "rf_online_4gb.bin",
                "rf_online.exe",
                "rf_online_4gb.exe",
            ):
                raise ValueError("PID does not belong to the specified RF client")
            self.pid = pid
        except Exception:
            self.close()
            raise

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def read(self, address, size):
        if not self.handle or not 0 < size <= 16 * 1024 * 1024 or address < 0:
            raise ValueError("Invalid memory range or closed reader")
        buffer = ctypes.create_string_buffer(size)
        count = ctypes.c_size_t()
        if not self.api.ReadProcessMemory(
            self.handle, address, buffer, size, ctypes.byref(count)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if count.value != size:
            raise RuntimeError("Incomplete memory read")
        return buffer.raw

    def sections(self, base):
        header = self.read(base, 4096)
        if header[:2] != b"MZ":
            raise ValueError("Expected module header not found")
        pe = struct.unpack_from("<I", header, 0x3C)[0]
        if pe > 2048 or header[pe : pe + 4] != b"PE\0\0":
            raise ValueError("Unsupported module header")
        count = struct.unpack_from("<H", header, pe + 6)[0]
        optional_size = struct.unpack_from("<H", header, pe + 20)[0]
        start = pe + 24 + optional_size
        if count > 32 or start + count * 40 > len(header):
            raise ValueError("Unsupported section table")
        result = []
        for index in range(count):
            offset = start + index * 40
            name = header[offset : offset + 8].rstrip(b"\0").decode("ascii")
            size, rva = struct.unpack_from("<II", header, offset + 8)
            result.append({"name": name, "address": base + rva, "size": size})
        return result


CLIENT_SHA256 = "b50c4165dbd99b2612826e727342f59d4b790dc4706b7c1357d381e9b2621ae2"
CLIENT_4GB_SHA256 = "c96bd1610056ea8ff0c8eacdb33405a8d5e618b4d9d9d74c5c3b8536cdc57cbd"
CLIENT_20261024_SHA256 = (
    "653527310758960a46667c806cfbceb212950329aaeca34c028ce7b2f52baa26"
)
CLIENT_4GB_20261024_SHA256 = (
    "e0e2b6e7fbdb96d3b4e562621508c1c032157634dc01fb172514b6254a23d6cd"
)
# These packed executables were checked in running clients: all state, ammo,
# selection and combat fingerprints and the live data layout match. A filename
# or the LargeAddressAware flag alone does not establish compatibility.
SUPPORTED_CLIENT_SHA256 = frozenset(
    (
        CLIENT_SHA256,
        CLIENT_4GB_SHA256,
        CLIENT_20261024_SHA256,
        CLIENT_4GB_20261024_SHA256,
    )
)
# Fingerprints of the level setter, position getters and HUD coordinate getter.
# Resolved from this running build, not offsets borrowed from another server.
SIGNATURES = {
    0x444270: "558bec51894dfc8b45fc8b4d088988244000008be55dc20400",
    0x426830: "558bec51894dfc8b45fcd940508be55dc3",
    0x426850: "558bec51894dfc8b45fcd940588be55dc3",
    0x4124F0: "558bec51894dfc8b45fcd940548be55dc3",
    0x68AC70: "558bec51894dfc8b45fc05200500008be55dc3",
    0x52016E: "8b0df8b53302e8d766f0ff83ec08dd1c248b0df8b53302e86623efff83ec08dd1c248b0df8b53302e89566f0ff",
    0x68A6C3: "8b0de4b63302894dfc8b4dfce89c0500008b5004528b4dfce8900500008b005068181aa6",
    0x6FA640: "558bec51894dfc8b45fc8b4d0889480c",
    0x6F93D0: "558bec83ec4456894dec837d08ff75098b45ec8b480c894d08",
    0x6F94C4: "8b450869c0cc0100008b4dec8b51048d4402645068",
}
AVATAR_POINTER = 0x233B5F8
HUD_POINTER = 0x233B67C
MAP_POINTER = 0x233B6E4
LOCATION_POINTER = 0x233B5E4


@dataclass(frozen=True)
class GameLocation:
    index: int
    code: str
    name: str
    sprite: str


@dataclass(frozen=True)
class GameState:
    identity: tuple[int, int, str]
    level: int
    coordinates: tuple[int, int]
    world_xyz: tuple[float, float, float]
    location: GameLocation | None = None


def u32(reader, address):
    return struct.unpack("<I", reader.read(address, 4))[0]


def verify_build(reader):
    with reader.path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    reader.build_sha256 = digest
    if digest not in SUPPORTED_CLIENT_SHA256:
        raise ValueError(
            f"Клиент {reader.path.name} не поддерживается чтением памяти "
            f"(SHA-256 {digest[:12]}…)."
        )
    for address, value in SIGNATURES.items():
        expected = bytes.fromhex(value)
        if reader.read(address, len(expected)) != expected:
            raise ValueError(
                f"Код клиента не совпадает с проверенной сборкой: 0x{address:08X}."
            )


def memory_error_message(error):
    if getattr(error, "winerror", None) == 5:
        return (
            "Нет доступа к памяти клиента (Windows 5). Игра и оверлей должны "
            "работать с теми же правами, предпочтительно без администратора."
        )
    return str(error)


def read_location(reader):
    # This manager's index is set on world entry (6FA640), independently of the
    # map selected for browsing in the game's map UI. Records are 0x1CC bytes.
    manager = u32(reader, LOCATION_POINTER)
    if manager < 0x10000 or manager % 4:
        raise ValueError("Локация ещё не загружена.")
    header = reader.read(manager + 4, 12)
    table, count, index = struct.unpack("<III", header)
    if table < 0x10000 or table % 4 or not 0 <= index < count <= 256:
        raise ValueError("Переход между локациями ещё не завершён.")
    row = reader.read(table + index * 0x1CC, 0x1CC)
    if struct.unpack_from("<I", row)[0] != index:
        raise ValueError("Данные локации не совпадают с её индексом.")

    def string(start, size, encoding):
        field = row[start : start + size]
        if b"\0" not in field:
            raise ValueError("Неверное имя локации.")
        return field.split(b"\0", 1)[0].decode(encoding)

    code = string(4, 32, "ascii")
    name = string(36, 64, "cp1251")
    sprite = PureWindowsPath(string(0xE4, 128, "ascii")).name
    if not code or not name or not sprite.lower().endswith(".spr"):
        raise ValueError("Имя или карта локации недоступны.")
    location = GameLocation(index, code, name, sprite)
    return location, (manager, header)


def read_state(reader):
    pointers = tuple(u32(reader, a) for a in (AVATAR_POINTER, HUD_POINTER, MAP_POINTER))
    avatar, hud, map_object = pointers
    for pointer, expected_vtable in zip(pointers, (0xA41E4C, 0xA5A91C, 0xA613C4)):
        if pointer < 0x10000 or pointer % 4 or u32(reader, pointer) != expected_vtable:
            raise ValueError("Персонаж или игровой интерфейс ещё не загружен.")
    location, (manager, location_header) = read_location(reader)
    name = (
        reader.read(avatar + 0x10, 32)
        .split(b"\0", 1)[0]
        .decode("cp1251", errors="replace")
    )
    level = u32(reader, avatar + 0x4024)
    hud_level = reader.read(hud + 0x9B0, 1)[0]
    coordinates = struct.unpack("<ii", reader.read(map_object + 0x520, 8))
    xyz = struct.unpack("<fff", reader.read(avatar + 0x50, 12))
    if not name or not 1 <= level <= 150 or level != hud_level:
        raise ValueError("Уровень персонажа ещё не подтверждён интерфейсом.")
    if not all(0 <= n <= 100 for n in coordinates) or not all(
        math.isfinite(n) and abs(n) < 1e7 for n in xyz
    ):
        raise ValueError("Координаты пока недоступны.")
    if pointers != tuple(
        u32(reader, a) for a in (AVATAR_POINTER, HUD_POINTER, MAP_POINTER)
    ):
        raise ValueError("Персонаж или карта сменились во время чтения.")
    if (
        u32(reader, LOCATION_POINTER) != manager
        or reader.read(manager + 4, 12) != location_header
    ):
        raise ValueError("Локация сменилась во время чтения.")
    return GameState((reader.pid, avatar, name), level, coordinates, xyz, location)


class MemorySource:
    def __init__(self):
        self.reader = None
        self.retry_pid = self.retry_error = None
        self.retry_at = 0
        self.diagnostic = {"state": "waiting", "message": "Ожидание клиента игры."}

    def close(self):
        if self.reader:
            self.reader.close()
            self.reader = None
        self.retry_pid = self.retry_error = None
        self.retry_at = 0
        self.diagnostic = {"state": "waiting", "message": "Ожидание клиента игры."}

    def read(self, window):
        info, reader, verified, cached_error = {}, None, False, False
        try:
            pid = window_process_id(window.handle)
            info["pid"] = pid
            if self.retry_pid == pid and time.monotonic() < self.retry_at:
                cached_error = True
                raise self.retry_error
            if self.reader is None or self.reader.pid != pid:
                self.close()
                self.reader = ClientReader(pid)
                reader = self.reader
                verify_build(self.reader)
            reader, verified = self.reader, True
            state = read_state(reader)
            self.diagnostic = {
                **info,
                "state": "ready",
                "message": "Память клиента доступна.",
                "client": reader.path.name,
                "client_sha256": reader.build_sha256,
            }
            return state
        except (OSError, ValueError, RuntimeError) as exc:
            if cached_error:
                raise
            if reader is not None:
                info.update(client=str(reader.path.name))
                digest = getattr(reader, "build_sha256", None)
                if isinstance(digest, str):
                    info["client_sha256"] = digest
            if not verified or isinstance(exc, OSError):
                self.close()
                # An updated/unsupported client used to be opened and hashed
                # again at every DPS poll (20/s). Retry connection failures at
                # most once per five seconds; a different PID retries at once.
                self.retry_pid, self.retry_error = info.get("pid"), exc
                self.retry_at = time.monotonic() + 5
            self.diagnostic = {
                **info,
                "state": "error",
                "message": memory_error_message(exc),
                "error_type": type(exc).__name__,
                "winerror": getattr(exc, "winerror", None),
            }
            raise
