"""Windows GUI lifecycle with a deliberately absent caster; no game actions."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import QApplication
from rfbuffer.desktop import SettingsWindow
from rfbuffer.desktop_state import character_directory, discover_characters
from rfbuffer.windows import MonitorLock, StopEvent


def main():
    name = f"RFBufferTest{os.getpid()}"
    assert all(client["name"].casefold() != name.casefold() for client in discover_characters()[0])
    app = QApplication([])
    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return
            time.sleep(.03)
        raise AssertionError("GUI lifecycle timed out")
    with tempfile.TemporaryDirectory(prefix="rfbuffer-desktop-test-") as temporary:
        window = SettingsWindow(Path(temporary), discover=False)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.character.setEditText(name)
        window.hotbar.set_binding(3, 9)
        window.show()
        output = character_directory(Path(temporary), name)
        try:
            window.start()
            wait(lambda: window.state.text() == "Ожидает персонажа")
            report = json.loads((output / "status.json").read_text(encoding="utf-8"))
            assert report["run_id"] == window.run_id
            assert report["mode"] == "waiting" and not report["casting_enabled"]
            config = json.loads((output / "config.json").read_text(encoding="utf-8"))
            assert (config["hotbar_row"], config["hotbar_slot"]) == (3, 9)
            assert not window.form_widget.isEnabled()
            first = window.run_id
            window.stop()
            wait(lambda: window.worker.state() == QProcess.NotRunning and not MonitorLock(name).is_running())
            window.start()
            wait(lambda: window.state.text() == "Ожидает персонажа")
            assert window.run_id != first
            window.close()
            wait(lambda: not window.isVisible() and window.worker.state() == QProcess.NotRunning)
            assert not MonitorLock(name).is_running()
            print("PASS: GUI save/start/wait/stop/restart/close; new run identity; no game actions")
        finally:
            StopEvent(name).signal()
            wait(lambda: window.worker.state() == QProcess.NotRunning)
            window.close()


if __name__ == "__main__":
    main()
