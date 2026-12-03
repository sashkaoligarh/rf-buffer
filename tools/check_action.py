"""Exercise only our disposable helper: expired commands and invalid layouts.

Never targets RF Online. This cannot establish a working cast.
"""
import ctypes
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rfbuffer import action
from rfbuffer.action import Action, dispatch
from rfbuffer.transport import NativeTransport
from rfbuffer.windows import Window


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action-dir", type=Path)
    args = parser.parse_args()
    if args.action_dir:
        directory = args.action_dir.resolve()
        action.action_directory = lambda: directory
    helper = subprocess.Popen(
        [str(ROOT / "out/probe/RFBufferProbe32.exe"), "--test-window"],
        stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    hwnd = None
    try:
        hwnd = int(helper.stdout.readline())
        window = Window(hwnd, helper.pid)
        exercise(window)
        transport = NativeTransport([str(action.action_directory() / "RFBufferAction32.exe"), "--serve"])
        try:
            transport.start()
            until = time.monotonic() + 30
            while not transport.ready and not transport.error and time.monotonic() < until:
                time.sleep(.02)
            assert transport.ready, transport.error
            process = transport.process
            exercise(window, transport)
            assert transport.process is process and process.poll() is None
        finally:
            transport.close()
        assert process.poll() == 0
        print("PASS (helper only): one-shot and persistent loader; expired/invalid binding/layout refused; callbacks scoped; foreground preserved; clean shutdown")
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


def exercise(window, transport=None):
    def no_focus_takeover(result):
        # The user may switch unrelated windows while this disposable test runs.
        return result["foreground_unchanged"] or (
            result["caster_was_foreground"] is False and result["caster_is_foreground"] is False)
    def send(request, *, expired=False):
        return dispatch(window, request, execute=True, expired=expired, transport=transport)
    expired = send(Action(), expired=True)
    assert expired["result"] == "expired" and expired["invoked"] is False, expired
    assert expired["callback_matches"] and no_focus_takeover(expired), expired
    layout_request = Action()
    layout_request.buffId = 1
    layout_request.hotbarRow, layout_request.hotbarSlot = 1, 5
    invalid = send(layout_request)
    assert invalid["result"] in ("read_fault", "layout_mismatch") and invalid["invoked"] is False, invalid
    assert invalid["callback_matches"] and no_focus_takeover(invalid), invalid
    assert expired["phase"] == invalid["phase"] == 2
    assert expired["transport_returncode"] == invalid["transport_returncode"] == 0
    for row, slot in ((0, 5), (6, 5), (1, 0), (1, 11), (0xffffffff, 0xffffffff)):
        request = Action()
        request.hotbarRow, request.hotbarSlot = row, slot
        request.buffId = 1
        result = send(request)
        assert result["result"] == "wrong_skill" and result["invoked"] is False, result
        assert result["callback_matches"] and no_focus_takeover(result), result
        assert result["phase"] == 2 and result["transport_returncode"] == 0, result
    for buff_id, mode, skill in ((0, 1, 1), (2, 1, 1), (9, 1, 1), (0xffffffff, 1, 1),
                                 (1, 2, 1), (7, 0, 1), (7, 1, 0), (8, 0, 1), (8, 1, 0)):
        request = Action()
        request.hotbarRow, request.hotbarSlot = 1, 5
        request.buffId, request.bindingMode, request.buffSkill = buff_id, mode, skill
        result = send(request)
        assert result["result"] == "wrong_skill" and result["invoked"] is False, result
        assert result["phase"] == 2 and result["callback_matches"] and result["transport_returncode"] == 0, result

if __name__ == "__main__":
    main()
