"""Exercise actual Qt controls on a hidden Windows window; never starts a worker."""
import ctypes
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from rfbuffer.desktop import SettingsWindow
from rfbuffer.buffs import BUFFS, BY_ID
from rfbuffer.desktop_state import load_settings


def main():
    app = QApplication([])
    with tempfile.TemporaryDirectory(prefix="rfbuffer-controls-") as temporary:
        window = SettingsWindow(Path(temporary), discover=False)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        assert window.windowFlags() & Qt.FramelessWindowHint
        api = ctypes.WinDLL("user32")
        api.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        api.GetWindowLongW.restype = ctypes.c_long
        assert not (api.GetWindowLongW(int(window.winId()), -16) & 0x00C00000), "Native caption still present"
        assert window.hotbar.binding() == (1, 5)
        window.hotbar.row.setCurrentIndex(4)
        QTest.mouseClick(window.hotbar.slots.button(10), Qt.LeftButton)
        assert window.hotbar.binding() == (5, 10)
        assert not window.hotbar.slots.button(5).isChecked()
        QTest.mouseClick(window.hotbar.slots.button(10), Qt.LeftButton)
        assert window.hotbar.binding() == (5, 10), "Clicking selected slot must not clear it"
        window.character.setEditText("SettingsTest")
        assert window.save()
        saved = json.loads((Path(temporary) / "settings.json").read_text(encoding="utf-8"))
        assert (saved["hotbar_row"], saved["hotbar_slot"]) == (5, 10)
        assert saved["binding_mode"] == "spellbook" and len(saved["buffs"]) == 7
        assert load_settings(Path(temporary) / "settings.json").requested_buffs("источник силы") == ("force_source",)
        original_rules = window.buff_settings.rules()
        window.buff_settings.load(tuple(r for r in original_rules if r.id != "force_source"))
        assert not window.buff_settings.enabled["force_source"].isChecked()
        assert window.settings().requested_buffs("источник") == ()
        assert window.settings().requested_buffs("точн") == ("accuracy",)
        window.buff_settings.load(original_rules)
        window.buff_settings.words["accuracy"].setText("custom accuracy")
        window.buff_settings.enabled["accuracy"].setChecked(False)
        assert window.save()
        configured = load_settings(Path(temporary) / "settings.json")
        assert "accuracy" not in configured.requested_buffs("all")
        assert not configured.requested_buffs("custom accuracy")
        window.buff_settings.enabled["accuracy"].setChecked(True)
        preset = window.buff_settings.findChildren(QPushButton, "presetButton")[[b.id for b in BUFFS].index("accuracy")]
        QTest.mouseClick(preset, Qt.LeftButton)
        assert window.buff_settings.words["accuracy"].text() == ", ".join(BY_ID["accuracy"].keywords)
        assert window.save()
        assert load_settings(Path(temporary) / "settings.json").requested_buffs("баф accuracy") == ("accuracy",)
        interval = window.interval
        assert not interval.minus.isEnabled()
        QTest.mouseClick(interval.plus, Qt.LeftButton)
        assert interval.value() == 1.1
        QTest.mouseClick(interval.minus, Qt.LeftButton)
        assert interval.value() == 1 and not interval.minus.isEnabled()
        interval.editor.lineEdit().setText("2.5 с")
        QTest.mouseClick(interval.plus, Qt.LeftButton)
        assert interval.value() == 2.6, interval.value()
        interval.editor.lineEdit().setText("3,5 с")
        QTest.keyClick(interval.editor, Qt.Key_Return)
        assert interval.value() == 3.5
        QTest.keyClick(interval.editor, Qt.Key_Up)
        assert interval.value() == 3.6
        interval.setValue(60)
        assert not interval.plus.isEnabled()
        interval.editor.lineEdit().setText("30 с")
        assert interval.plus.isEnabled(), "Plus must recover while editing away from maximum"
        QTest.mouseClick(interval.plus, Qt.LeftButton)
        assert interval.value() == 30.1
        interval.setValue(1)
        QTest.mousePress(interval.plus, Qt.LeftButton)
        QTest.qWait(680)
        QTest.mouseRelease(interval.plus, Qt.LeftButton)
        assert 1.2 <= interval.value() <= 2, interval.value()
        window.ttl.setValue(20)
        QTest.mouseClick(window.ttl.plus, Qt.LeftButton)
        assert window.ttl.value() == 21
        QTest.mouseClick(window.ttl.minus, Qt.LeftButton)
        assert window.ttl.value() == 20
        # Wheel must not alter values or change the selected caster.
        select = window.character
        select.addItems(["BufferOne", "BufferTwo", "БафферТри"])
        select.setCurrentIndex(0)
        for widget, value in ((interval.editor, interval.value()), (select, select.currentText())):
            wheel = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, 120),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(widget, wheel)
            actual = widget.value() if widget is interval.editor else widget.currentText()
            assert value == actual
        popup = select.view().window()
        popup.setAttribute(Qt.WA_DontShowOnScreen)
        select.showPopup()
        app.processEvents()
        assert select.view().objectName() == "characterList"
        assert select.view().visualRect(select.model().index(0, 0)).height() >= 36
        destination = ROOT / "out/build/controls-popup.png"
        destination.parent.mkdir(parents=True, exist_ok=True)
        assert popup.grab().save(str(destination))
        item = select.view().visualRect(select.model().index(1, 0)).center()
        QTest.mouseClick(select.view().viewport(), Qt.LeftButton, pos=item)
        assert select.currentText() == "BufferTwo", select.currentText()
        select.hidePopup()
        assert window.resize_edges(QPoint(0, 0)) == Qt.TopEdge | Qt.LeftEdge
        assert window.resize_edges(QPoint(100, 100)) == Qt.Edges()
        QTest.mouseClick(window.titlebar.maximize, Qt.LeftButton)
        app.processEvents()
        assert window.isMaximized() and window.titlebar.maximize.glyph == "restore"
        assert not window.resize_edges(QPoint(0, 0))
        QTest.mouseClick(window.titlebar.maximize, Qt.LeftButton)
        app.processEvents()
        assert not window.isMaximized() and window.titlebar.maximize.glyph == "maximize"
        QTest.mouseClick(window.titlebar.minimize, Qt.LeftButton)
        assert window.isMinimized()
        window.showNormal()
        QTest.mouseDClick(window.titlebar, Qt.LeftButton, pos=QPoint(300, 25))
        assert window.isMaximized()
        window.showNormal()
        QTest.mouseClick(window.titlebar.close_button, Qt.LeftButton)
        app.processEvents()
        assert not window.isVisible()
        print("PASS: native frameless HWND; hotbar choice/save; +/- click/hold/ranges/manual decimal input; wheel ignored; styled popup selection; custom minimize/maximize/restore/close")


if __name__ == "__main__":
    main()
