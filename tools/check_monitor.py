"""Read-only live smoke test, including simultaneous-launch rejection."""

import ctypes
from ctypes import wintypes as W
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    foreground = ctypes.windll.user32.GetForegroundWindow()
    with tempfile.TemporaryDirectory(prefix="rfbuffer-check-") as directory:
        output = Path(directory)
        command = [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "rfbuffer",
            "--output",
            directory,
        ]
        child = subprocess.Popen(
            command + ["--seconds", "12"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            deadline = time.monotonic() + 4
            while (
                not (output / "status.json").exists()
                and child.poll() is None
                and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            if not (output / "status.json").exists():
                raise RuntimeError("No monitor snapshot")
            status = json.loads((output / "status.json").read_text(encoding="utf-8"))
            if status["mode"] != "monitor_only":
                raise RuntimeError(f"Live reader not available: {status}")
            # Reproduce the Windows sharing violation that used to kill the
            # monitor. Hold only this test's status file, never game memory.
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p,
                                          W.DWORD, W.DWORD, W.HANDLE]
            kernel.CreateFileW.restype = W.HANDLE
            kernel.CloseHandle.argtypes, kernel.CloseHandle.restype = [W.HANDLE], W.BOOL
            handle = kernel.CreateFileW(str(output / "status.json"), 0x80000000,
                                        3, None, 3, 0, None)  # no FILE_SHARE_DELETE
            if handle == W.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                locked_status = json.loads((output / "status.json").read_text(encoding="utf-8"))
                time.sleep(2)
                assert child.poll() is None, "Status file lock stopped the monitor"
                log = (output / "monitor.log").read_text(encoding="utf-8")
                assert "Не удалось обновить файл состояния" in log, log
            finally:
                kernel.CloseHandle(handle)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                recovered = json.loads((output / "status.json").read_text(encoding="utf-8"))
                if recovered["updated_at"] != locked_status["updated_at"]:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Status writes did not recover after unlocking")
            assert child.poll() is None
            duplicate = subprocess.run(
                command + ["--once"],
                check=False,
                cwd=ROOT,
                capture_output=True,
                encoding="utf-8",
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            assert duplicate.returncode == 1 and "уже запущен" in duplicate.stderr, (
                duplicate
            )
            stop = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "rfbuffer", "--stop"],
                check=False, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            assert stop.returncode == 0 and "Остановка запрошена" in stop.stdout, stop
            transcript, _ = child.communicate(timeout=12)
            assert child.returncode == 0, transcript
            stopped = json.loads((output / "status.json").read_text(encoding="utf-8"))
            assert stopped["mode"] == "stopped" and stopped["casting_enabled"] is False
            assert stopped["identity"][2] == "JASTIP"
            print(
                json.dumps(
                    {
                        "character": stopped["identity"][2],
                        "pid": stopped["identity"][0],
                        "nearby_players": stopped["nearby_players"],
                        "skipped_players": stopped["skipped_players"],
                        "foreground_unchanged": ctypes.windll.user32.GetForegroundWindow()
                        == foreground,
                        "duplicate_rejected": True,
                        "stopped_status_written": True,
                        "stop_command_verified": True,
                        "status_lock_survived": True,
                        "status_writes_recovered": True,
                        "casting_enabled": False,
                    },
                    ensure_ascii=False,
                )
            )
        finally:
            if child.poll() is None:
                try:
                    child.communicate(timeout=12)
                except subprocess.TimeoutExpired:
                    child.terminate()
                    child.communicate(timeout=5)
            if child.stdout:
                child.stdout.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
