"""Explicit ping-only trial on a freshly discovered and verified JASTIP.

This is separate from check_probe.py, which only uses our disposable helper.
There are no gameplay calls in the probe DLL.
"""

import argparse
import ctypes
from ctypes import wintypes as W
from datetime import UTC, datetime
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfbuffer.source import Source
from rfbuffer.client import read_state
from rfbuffer.windows import user32, window_process_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-load", action="store_true")
    parser.add_argument("--foreground-character", help="Require this verified character to stay active")
    args = parser.parse_args(argv)
    if not args.allow_load:
        parser.error("The live ping-only trial requires --allow-load")
    api = user32()
    api.GetForegroundWindow.argtypes = []
    api.GetForegroundWindow.restype = W.HWND
    api.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    api.GetWindowThreadProcessId.restype = W.DWORD
    source = Source("JASTIP")
    foreground_source = Source(args.foreground_character) if args.foreground_character else None
    try:
        foreground_identity = None
        if foreground_source:
            foreground_source.attach()
            foreground_identity = read_state(foreground_source.reader).identity
        source.attach()
        before = read_state(source.reader)
        window = source.window
        pid = W.DWORD()
        tid = api.GetWindowThreadProcessId(window.handle, ctypes.byref(pid))
        if not tid or pid.value != before.identity[0]:
            raise RuntimeError("Window changed before probe")
        foreground = api.GetForegroundWindow()
        if foreground_source and foreground != foreground_source.window.handle:
            raise RuntimeError("Requested foreground character is not the active window")
        run = subprocess.run(
            [str(ROOT / "out/probe/RFBufferProbe32.exe"), "--probe",
             str(window.handle), "--allow-load"],
            capture_output=True, text=True, timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
        result = json.loads(run.stdout)
        after = read_state(source.reader)
        foreground_identity_unchanged = (
            foreground_source is None
            or (read_state(foreground_source.reader).identity == foreground_identity
                and window_process_id(foreground_source.window.handle) == foreground_identity[0])
        )
        report = {
            "updated_at": datetime.now(UTC).isoformat(),
            "mode": "ping_only",
            "casting_enabled": False,
            "character": after.identity[2],
            "client_sha256": source.reader.build_sha256,
            "hwnd": window.handle,
            "was_foreground": foreground == window.handle,
            "foreground_unchanged": api.GetForegroundWindow() == foreground,
            "foreground_character": args.foreground_character,
            "foreground_identity_unchanged": foreground_identity_unchanged,
            "identity_unchanged": before.identity == after.identity and before.location == after.location,
            "window_unchanged": window_process_id(window.handle) == pid.value,
            "callback_matches": result.get("pid") == pid.value
            == result.get("callback_pid") and result.get("tid") == tid
            == result.get("callback_tid"),
            "probe": result,
        }
        report["passed"] = (
            run.returncode == result.get("result") == 0
            and result.get("foreground_unchanged") is True
            and all(report[k] for k in (
                "foreground_unchanged", "identity_unchanged",
                "window_unchanged", "callback_matches",
                "foreground_identity_unchanged",
            ))
        )
        output = ROOT / "out/game-probe.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["passed"] else 1
    finally:
        source.close()
        if foreground_source:
            foreground_source.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
