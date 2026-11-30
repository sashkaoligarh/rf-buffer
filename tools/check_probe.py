"""Exercise the ping DLL against our disposable Windows process, never RF Online."""

import ctypes
import json
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
exe = root / "out/probe/RFBufferProbe32.exe"
child = subprocess.Popen([str(exe), "--test-window"], stdout=subprocess.PIPE, text=True)
hwnd = None
try:
    hwnd = int(child.stdout.readline())
    run = subprocess.run(
        [str(exe), "--test-probe", str(hwnd)],
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )
    print(run.stdout, end="")
    report = json.loads(run.stdout)
    assert run.returncode == 0 and report["result"] == 0
    assert report["pid"] == child.pid == report["callback_pid"]
    assert report["tid"] == report["callback_tid"]
    assert report["foreground_unchanged"]
    rejected = subprocess.run(
        [str(exe), "--probe", str(hwnd), "--allow-load"],
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert rejected.returncode == 3, rejected
    invalid = subprocess.run(
        [str(exe), "--test-probe", "0"], capture_output=True, timeout=5, check=False
    )
    assert invalid.returncode == 13, invalid
    print(
        "PASS: scoped callback, foreground preserved, non-JASTIP and invalid windows rejected"
    )
finally:
    if child.poll() is None:
        if hwnd:
            ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
        try:
            child.wait(timeout=12)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait(timeout=5)
