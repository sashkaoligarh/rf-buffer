"""Exercise only our disposable helper: expired commands and invalid layouts.

Never targets RF Online. This cannot establish a working cast.
"""
import ctypes
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rfbuffer.action import Action, dispatch
from rfbuffer.windows import Window


def main():
    helper = subprocess.Popen(
        [str(ROOT / "out/probe/RFBufferProbe32.exe"), "--test-window"],
        stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    hwnd = None
    try:
        hwnd = int(helper.stdout.readline())
        window = Window(hwnd, helper.pid)
        expired = dispatch(window, Action(), execute=True, expired=True)
        assert expired["result"] == "expired" and expired["invoked"] is False, expired
        assert expired["callback_matches"] and expired["foreground_unchanged"], expired
        layout_request = Action()
        layout_request.hotbarRow, layout_request.hotbarSlot = 1, 5
        invalid = dispatch(window, layout_request, execute=True)
        assert invalid["result"] in ("read_fault", "layout_mismatch") and invalid["invoked"] is False, invalid
        assert invalid["callback_matches"] and invalid["foreground_unchanged"], invalid
        assert expired["phase"] == invalid["phase"] == 2
        assert expired["transport_returncode"] == invalid["transport_returncode"] == 0
        for row, slot in ((0, 5), (6, 5), (1, 0), (1, 11), (0xffffffff, 0xffffffff)):
            request = Action()
            request.hotbarRow, request.hotbarSlot = row, slot
            result = dispatch(window, request, execute=True)
            assert result["result"] == "wrong_skill" and result["invoked"] is False, result
            assert result["callback_matches"] and result["foreground_unchanged"], result
            assert result["phase"] == 2 and result["transport_returncode"] == 0, result
        print("PASS (helper only): expired, invalid binding and invalid-layout requests refused; scoped callbacks; foreground preserved")
    finally:
        if helper.poll() is None:
            if hwnd:
                ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
            try:
                helper.wait(timeout=12)
            except subprocess.TimeoutExpired:
                helper.terminate()
                helper.wait(timeout=5)
        if helper.stdout:
            helper.stdout.close()


if __name__ == "__main__":
    main()
