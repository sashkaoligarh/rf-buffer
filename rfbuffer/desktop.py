"""Windows settings window; the independent worker owns all game operations."""
import json
import sys
import secrets
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QScrollArea,
    QLabel, QLayout, QLineEdit, QPushButton, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView,
)

from .desktop_state import (
    REASONS, character_directory, data_directory, discover_characters,
    health, load_settings, save_settings,
)
from .desktop_widgets import (
    STYLE, ActivityTable, CharacterSelect, FramelessWindow, HotbarPicker, IconButton, NumberStepper, TitleBar,
)
from .policy import Settings
from .buffs import ALL_KEYWORDS
from .desktop_buffs import BuffSettings
from .windows import MonitorLock, StopEvent, process_alive

ROOT = Path(__file__).resolve().parents[1]


class Discovery(QThread):
    result = Signal(object, object)

    def run(self):
        try:
            self.result.emit(*discover_characters())
        except Exception as error:
            self.result.emit([], [str(error)])


class SettingsWindow(FramelessWindow):
    def __init__(self, root=None, *, discover=True):
        super().__init__()
        self.root = root or data_directory()
        self.root.mkdir(parents=True, exist_ok=True)
        self.worker = QProcess(self)
        self.worker.setProcessChannelMode(QProcess.MergedChannels)
        self.worker.readyReadStandardOutput.connect(self.read_worker_output)
        self.worker.finished.connect(self.worker_finished)
        self.worker.errorOccurred.connect(self.worker_error)
        self.worker_text = ""
        self.run_id = None
        self.active_character = None
        self.started_at = 0
        self.stopping = False
        self.closing = False
        self.discovery = None
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("RFBuffer — Баффы")
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "assets/app.svg")))
        self.resize(940, 960)
        self.setMinimumSize(820, 760)
        self.setStyleSheet(STYLE)
        self.shell = QFrame()
        self.shell.setMouseTracking(True)
        self.shell.setObjectName("shell")
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(1, 1, 1, 1)
        shell_layout.setSpacing(0)
        self.titlebar = TitleBar(self)
        shell_layout.addWidget(self.titlebar)
        body = QWidget()
        body.setMouseTracking(True)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(10)
        shell_layout.addWidget(body, 1)

        def label(text, name="muted"):
            item = QLabel(text)
            item.setObjectName(name)
            return item

        def button(text, callback, name=None):
            item = QPushButton(text)
            if name:
                item.setObjectName(name)
            item.setFixedHeight(40)
            item.setCursor(Qt.PointingHandCursor)
            item.clicked.connect(callback)
            return item

        status_card = QFrame()
        status_card.setObjectName("statusCard")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(16, 12, 16, 12)
        status_layout.setSpacing(4)
        headline = QHBoxLayout()
        headline.setSpacing(8)
        self.state_dot = label("•", "stateDot")
        self.state = label("Остановлен", "state")
        headline.addWidget(self.state_dot)
        headline.addWidget(self.state)
        headline.addStretch()
        status_layout.addLayout(headline)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        status_layout.addWidget(self.detail)
        self.connection = label("Клиент не подключён")
        self.connection.setTextInteractionFlags(Qt.TextSelectableByMouse)
        status_layout.addWidget(self.connection)
        layout.addWidget(status_card)

        settings_card = QFrame()
        settings_card.setObjectName("settingsCard")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(16, 14, 16, 14)
        settings_layout.setSpacing(10)
        settings_head = QHBoxLayout()
        settings_head.addWidget(label("Настройки баффера", "section"))
        settings_head.addStretch()
        self.lock_hint = label("Для изменения остановите баффер")
        settings_head.addWidget(self.lock_hint)
        settings_layout.addLayout(settings_head)
        self.form_widget = QWidget()
        self.form_widget.setObjectName("buffForm")
        form = QVBoxLayout(self.form_widget)
        form.setSizeConstraint(QLayout.SetMinimumSize)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(10)
        self.character = CharacterSelect()
        self.character.currentTextChanged.connect(self.refresh)
        self.scan = IconButton("refresh", "Обновить список персонажей")
        self.scan.setFixedSize(42, 42)
        self.scan.clicked.connect(self.discover)
        row = QHBoxLayout()
        row.setSpacing(8)
        field = label("Персонаж", "fieldLabel")
        field.setFixedWidth(100)
        row.addWidget(field)
        row.addWidget(self.character, 1)
        row.addWidget(self.scan)
        form.addLayout(row)
        self.book_mode = QCheckBox("Брать баффы из списка умений · панель не требуется")
        self.book_mode.setChecked(True)
        form.addWidget(self.book_mode)
        self.buff_settings = BuffSettings()
        self.keywords = self.buff_settings.words["speed"]
        form.addWidget(self.buff_settings)
        self.all_keywords = QLineEdit(", ".join(ALL_KEYWORDS))
        self.all_keywords.setFixedHeight(36)
        self.all_keywords.setAccessibleName("Слова для всего включённого набора")
        self.all_keywords.setToolTip("Отдельные слова; «баф вв» запрашивает только Ускорение. Пустое поле выключает общую просьбу.")
        row = QHBoxLayout()
        row.setSpacing(8)
        field = label("Весь набор", "fieldLabel")
        field.setFixedWidth(100)
        row.addWidget(field)
        row.addWidget(self.all_keywords, 1)
        form.addLayout(row)
        self.hotbar = HotbarPicker()
        self.binding_widget = QWidget()
        binding = QVBoxLayout(self.binding_widget)
        binding.setContentsMargins(0, 0, 0, 0)
        binding.setSpacing(6)
        binding.addWidget(label("Где стоит Ускорение · ячейки слева направо", "fieldLabel"))
        binding.addWidget(self.hotbar)
        form.addWidget(self.binding_widget)
        self.binding_widget.setVisible(False)
        self.book_mode.toggled.connect(lambda checked: self.binding_widget.setVisible(not checked))
        self.book_mode.setToolTip("Выключите для прежнего режима: только Ускорение из выбранной ячейки панели.")
        self.interval = NumberStepper(1, 60, .1, 1, 1, "Пауза между попытками")
        self.ttl = NumberStepper(1, 120, 1, 0, 20, "Срок заявки")
        numbers = QHBoxLayout()
        numbers.setSpacing(16)
        for text, control in (("Пауза между попытками", self.interval), ("Срок заявки в очереди", self.ttl)):
            column = QVBoxLayout()
            column.setSpacing(6)
            column.addWidget(label(text, "fieldLabel"))
            column.addWidget(control)
            numbers.addLayout(column, 1)
        form.addLayout(numbers)
        form_scroll = QScrollArea()
        form_scroll.viewport().setObjectName("buffViewport")
        form_scroll.setWidgetResizable(True)
        form_scroll.setFrameShape(QFrame.NoFrame)
        form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        form_scroll.setWidget(self.form_widget)
        form_scroll.setMinimumHeight(260)
        settings_layout.addWidget(form_scroll, 1)
        tags = QHBoxLayout()
        tags.setSpacing(8)
        tags.addWidget(label("Espada / Espadaa", "tag"))
        tags.addWidget(label("Общая просьба — весь включённый набор"))
        tags.addStretch()
        settings_layout.addLayout(tags)
        self.discovery_note = label("")
        self.discovery_note.setWordWrap(True)
        settings_layout.addWidget(self.discovery_note)
        layout.addWidget(settings_card, 3)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.start_button = button("Запустить", self.start, "start")
        self.stop_button = button("Остановить", self.stop, "stop")
        self.save_button = button("Сохранить", self.save)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.save_button)
        buttons.addStretch()
        buttons.addWidget(button("Журнал", self.open_logs))
        layout.addLayout(buttons)
        self.notice = label("", "notice")
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.notice.setVisible(False)
        layout.addWidget(self.notice)

        activity_card = QFrame()
        activity_card.setObjectName("activityCard")
        activity = QVBoxLayout(activity_card)
        activity.setContentsMargins(1, 12, 1, 8)
        activity.setSpacing(10)
        activity_head = QHBoxLayout()
        activity_head.setContentsMargins(14, 0, 14, 0)
        activity_head.addWidget(label("Активность", "section"))
        activity_head.addStretch()
        activity_head.addWidget(label("Белый чат и входящие ЛС"))
        activity.addLayout(activity_head)
        self.table = ActivityTable(0, 3)
        self.table.setHorizontalHeaderLabels(["Персонаж", "Просьба / последняя попытка", "Расстояние"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 140)
        self.table.setColumnWidth(2, 100)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setEditTriggers(ActivityTable.NoEditTriggers)
        self.table.setSelectionBehavior(ActivityTable.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setMinimumHeight(125)
        activity.addWidget(self.table, 1)
        layout.addWidget(activity_card, 1)
        footer = label("Свернуть — продолжить работу в фоне. Закрыть — остановить этот запуск.")
        footer.setWordWrap(True)
        layout.addWidget(footer)
        self.setCentralWidget(self.shell)
        try:
            saved = load_settings(self.root / "settings.json")
            self.character.setEditText(saved.character)
            self.buff_settings.load(saved.buffs)
            self.book_mode.setChecked(saved.binding_mode == "spellbook")
            self.all_keywords.setText(", ".join(saved.all_keywords))
            self.interval.setValue(max(saved.cast_interval, saved.repeat_interval))
            self.ttl.setValue(saved.request_ttl)
            self.hotbar.set_binding(saved.hotbar_row, saved.hotbar_slot)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as error:
            self.notice.setText(f"Не удалось прочитать настройки: {error}")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()
        if discover:
            QTimer.singleShot(0, self.discover)

    def settings(self):
        row, slot = self.hotbar.binding()
        return Settings(character=self.character.currentText().strip(),
                        hotbar_row=row, hotbar_slot=slot,
                        binding_mode="spellbook" if self.book_mode.isChecked() else "hotbar",
                        buffs=self.buff_settings.rules(spellbook=self.book_mode.isChecked()),
                        all_keywords=tuple(x.strip() for x in self.all_keywords.text().split(",") if x.strip()),
                        keywords=tuple(x.strip() for x in self.keywords.text().split(",") if x.strip()),
                        repeat_interval=self.interval.value(), cast_interval=self.interval.value(),
                        request_ttl=self.ttl.value())

    def save(self):
        try:
            save_settings(self.root / "settings.json", self.settings())
            self.notice.setText("Настройки сохранены.")
            return True
        except (OSError, ValueError, TypeError) as error:
            self.notice.setText(f"Не удалось сохранить: {error}")
            return False

    def discover(self):
        if self.discovery and self.discovery.isRunning():
            return
        self.scan.setEnabled(False)
        self.discovery_note.setText("Проверяю открытые клиенты…")
        self.discovery = Discovery(self)
        self.discovery.result.connect(self.discovered)
        self.discovery.start()

    def discovered(self, clients, errors):
        selected = self.character.currentText()
        self.character.blockSignals(True)
        self.character.clear()
        for client in clients:
            self.character.addItem(client["name"])
        self.character.setCurrentIndex(-1)
        self.character.setEditText(selected)
        self.character.blockSignals(False)
        self.scan.setEnabled(True)
        self.discovery_note.setText(
            f"Проверенных клиентов: {len(clients)}. "
            + ("Пропущено: " + " | ".join(errors) if errors else
               "После перезапуска игры поиск выбранного имени повторяется автоматически."))

    def start(self):
        if self.worker.state() != QProcess.NotRunning or not self.save():
            return
        try:
            settings = self.settings()
            if MonitorLock(settings.character).is_running():
                raise ValueError("Для этого персонажа баффер уже запущен. Сначала остановите его.")
            output = character_directory(self.root, settings.character)
            save_settings(output / "config.json", settings)
            self.run_id = secrets.token_hex(16)
            command = ["--config", str(output / "config.json"), "--output", str(output), "--cast", "--run-id", self.run_id]
            if getattr(sys, "frozen", False):
                program, command = sys.executable, ["--worker", *command]
            else:
                program, command = sys.executable, ["-m", "rfbuffer", *command]
            self.worker.setWorkingDirectory(str(ROOT))
            self.active_character = settings.character
            self.started_at = time.monotonic()
            self.worker_text = ""
            self.notice.clear()
            self.worker.start(program, command)
            self.refresh()
        except (OSError, ValueError, RuntimeError) as error:
            self.notice.setText(str(error))

    def stop(self):
        name = self.active_character or self.character.currentText().strip()
        if not name:
            return
        try:
            # During process startup the event might not exist yet; timer retries.
            StopEvent(name).signal()
            self.stopping = True
            self.notice.setText("Ожидаю завершение текущей проверки…")
        except (OSError, RuntimeError) as error:
            self.notice.setText(str(error))

    def read_worker_output(self):
        self.worker_text = (self.worker_text + bytes(self.worker.readAllStandardOutput()).decode("utf-8", errors="replace"))[-4000:]

    def worker_error(self, error):
        self.notice.setText("Ошибка запуска: " + self.worker.errorString())

    def worker_finished(self, code, status):
        self.read_worker_output()
        if code and self.active_character:
            try:
                self.worker_text = (character_directory(self.root, self.active_character) / "worker-error.log").read_text(encoding="utf-8")[-4000:]
            except OSError:
                pass
        self.active_character = None
        self.stopping = False
        self.notice.setText("Баффер остановлен." if code == 0 else
                            f"Баффер завершился с ошибкой {code}: {self.worker_text[-1500:]}")
        self.refresh()

    def refresh(self, *_):
        if not hasattr(self, "table"):
            return
        name = self.active_character or self.character.currentText().strip()
        owned = self.worker.state() != QProcess.NotRunning
        try:
            running = bool(name) and MonitorLock(name).is_running()
            report = {}
            if name:
                try:
                    report = json.loads((character_directory(self.root, name) / "status.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            if owned and report.get("run_id") != self.run_id:
                report = {}
            alive = owned or (running and process_alive(report.get("worker_pid")))
            self.state.setText(health(report, alive, name)[0])
            self.detail.setText(health(report, alive, name)[1])
            if running and not owned and not alive:
                self.state.setText("Другой экземпляр уже работает")
                self.detail.setText("Можно остановить его этой кнопкой, затем запустить с текущими настройками.")
            if owned and not report and time.monotonic() - self.started_at < 8:
                self.state.setText("Подключение…")
            identity = report.get("identity") or []
            self.connection.setText(
                f"{identity[2]} • PID {identity[0]} • карта {identity[-1]} • обновление {report.get('updated_at', '')[11:19]} UTC"
                if alive and len(identity) >= 4 else "Клиент не подключён")
            busy = owned or running
            self.start_button.setEnabled(bool(name) and not busy and not self.closing)
            self.stop_button.setEnabled(busy and not self.stopping)
            self.lock_hint.setVisible(bool(busy))
            self.form_widget.setEnabled(not busy and not self.closing)
            self.save_button.setEnabled(not busy and not self.closing)
            pending = report.get("pending", []) if alive else []
            self.buff_settings.show_availability(report.get("available_buffs")
                                                 if alive and report.get("binding_mode") == "spellbook" else None)
            last = report.get("last_action") if alive else None
            rows = list(pending)
            if last:
                rows.append({"name": last.get("target", ""), "status": last.get("result", ""),
                             "skill": last.get("skill", ""),
                             "error": last.get("error", ""), "distance_world_units": last.get("distance_world_units")})
            self.table.setRowCount(len(rows))
            for row, item in enumerate(rows):
                result = REASONS.get(item.get("status"), item.get("status", ""))
                if item.get("skill"):
                    result = item["skill"] + " · " + result
                if item.get("error"):
                    result += ": " + item["error"]
                distance = item.get("distance_world_units")
                for column, value in enumerate((item.get("name", ""), result,
                                                "—" if distance is None else f"{distance:.1f}")):
                    cell = QTableWidgetItem(value)
                    cell.setToolTip(value)
                    self.table.setItem(row, column, cell)
            if self.stopping and busy:
                StopEvent(name).signal()
                self.state.setText("Останавливается…")
            elif self.stopping:
                self.stopping = False
                self.notice.setText("Баффер остановлен.")
            if self.closing and not busy and not (self.discovery and self.discovery.isRunning()):
                QTimer.singleShot(0, self.close)
            self.update_status_style()
        except (OSError, ValueError, RuntimeError) as error:
            self.state.setText("Не удалось проверить состояние")
            self.detail.setText(str(error))

    def update_status_style(self):
        text = self.state.text()
        tone = "active" if text == "Работает в фоне" else (
            "idle" if text in ("Остановлен", "Подключение…", "Завершается", "Останавливается…") else "warning")
        for widget in (self.state, self.state_dot):
            if widget.property("tone") != tone:
                widget.setProperty("tone", tone)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        self.notice.setVisible(bool(self.notice.text()))

    def open_logs(self):
        name = self.active_character or self.character.currentText().strip()
        folder = character_directory(self.root, name) if name else self.root
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        # Gracefully stop; never kill a worker while a native callback may run.
        if self.worker.state() != QProcess.NotRunning:
            self.closing = True
            self.stop()
            event.ignore()
        elif self.discovery and self.discovery.isRunning():
            self.closing = True
            event.ignore()
        else:
            if not self.active_character and self.character.currentText().strip():
                self.save()
            event.accept()


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", action="store_true", help="Start the saved character")
    parser.add_argument("--self-test", type=Path, help="Render settings offscreen and test packaged assets; no game actions")
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    app.setApplicationName("RFBuffer")
    if args.self_test:
        import tempfile
        from .action import Action, action_directory
        import ctypes
        with tempfile.TemporaryDirectory(prefix="rfbuffer-ui-") as temporary:
            window = SettingsWindow(Path(temporary), discover=False)
            window.setAttribute(Qt.WA_DontShowOnScreen)
            window.character.setEditText("TestBuffer")
            assert window.save()
            assert load_settings(Path(temporary) / "settings.json").character == "TestBuffer"
            assert all((action_directory() / name).is_file() for name in ("RFBufferAction32.exe", "RFBufferAction32.dll"))
            assert ctypes.sizeof(Action) == 184
            window.show()
            app.processEvents()
            args.self_test.parent.mkdir(parents=True, exist_ok=True)
            assert window.grab().save(str(args.self_test.with_suffix(".png")))
            window.close()
            args.self_test.write_text(json.dumps({"gui": "passed", "settings": "passed", "native_assets": "passed", "ipc_size": 184}), encoding="utf-8")
        return 0
    try:
        with MonitorLock("settings", namespace="Desktop"):
            window = SettingsWindow()
            window.show()
            if args.start:
                QTimer.singleShot(0, window.start)
            return app.exec()
    except (OSError, RuntimeError) as error:
        # Avoid stealing game focus for a duplicate settings window.
        data_directory().mkdir(parents=True, exist_ok=True)
        (data_directory() / "desktop-error.log").write_text(str(error), encoding="utf-8")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
