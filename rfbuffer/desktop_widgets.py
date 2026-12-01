"""Desktop controls with consistent hit areas and explicit window behaviour."""
from PySide6.QtCore import QEvent, QLocale, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QAbstractSpinBox, QButtonGroup, QComboBox, QDoubleSpinBox, QFrame,
    QHBoxLayout, QLabel, QListView, QMainWindow, QPushButton, QStyledItemDelegate,
    QTableWidget, QVBoxLayout, QWidget,
)


STYLE = """
QWidget { color: #e4eaf1; font-family: 'Segoe UI'; font-size: 13px; }
QMainWindow { background: transparent; }
QFrame#shell { background: #10171f; border: 1px solid #34414f; border-radius: 12px; }
QFrame#shell[maximized="true"] { border-radius: 0; }
QWidget#titlebar { background: transparent; border-bottom: 1px solid #26313d; }
QLabel { background: transparent; border: none; }
QLabel#brand { font-size: 17px; font-weight: 700; color: #f2f7fb; }
QLabel#brandCaption { color: #7f91a4; font-size: 12px; }
QLabel#section { font-size: 14px; font-weight: 600; color: #eef3f8; }
QLabel#fieldLabel { color: #b8c6d4; font-size: 12px; }
QLabel#muted { color: #8195a9; font-size: 12px; }
QLabel#notice { color: #e5bd76; font-size: 12px; }
QLabel#state { font-size: 21px; font-weight: 600; color: #e4edf3; }
QLabel#state[tone="active"] { color: #72dfbd; }
QLabel#state[tone="warning"] { color: #e5bd76; }
QLabel#stateDot { color: #8195a9; font-size: 22px; }
QLabel#stateDot[tone="active"] { color: #72dfbd; }
QLabel#stateDot[tone="warning"] { color: #e5bd76; }
QFrame#statusCard { background: #15232c; border: 1px solid #2a3b49; border-radius: 10px; }
QFrame#settingsCard { background: #141e28; border: 1px solid #283745; border-radius: 10px; }
QFrame#activityCard { background: #141e28; border: 1px solid #283745; border-radius: 10px; }
QScrollArea { background: transparent; border: none; }
QWidget#buffForm, QWidget#buffViewport { background: #141e28; }
QCheckBox { background: transparent; spacing: 7px; }
QCheckBox:disabled { color: #8fa2b4; }
QPushButton#presetButton { padding: 0 4px; font-size: 12px; }
QLabel#tag { background: #1c2c38; color: #9fb5c7; border-radius: 5px; padding: 5px 9px; font-size: 12px; }
QLineEdit, QComboBox { background: #101923; border: 1px solid #354858; border-radius: 7px;
    padding: 0 12px; selection-background-color: #287b69; selection-color: #ffffff; }
QLineEdit:hover, QComboBox:hover { border-color: #597385; }
QLineEdit:focus, QComboBox:focus { border-color: #6bd5b6; }
QLineEdit:disabled, QComboBox:disabled { background: #15212c; color: #8fa2b4; border-color: #2a3b4a; }
QComboBox QLineEdit { background: transparent; border: none; padding: 0; }
QComboBox::drop-down { width: 38px; border: none; border-left: 1px solid #2c3f4e; }
QComboBox::down-arrow { image: none; }
QFrame#comboPopup { background: #172430; border: 1px solid #4b6576; border-radius: 8px; }
QListView#characterList { background: #172430; color: #dfeaf2; border: none; outline: none;
    selection-background-color: #25483f; selection-color: #91efcf; padding: 5px; }
QListView#characterList::item { min-height: 32px; padding: 4px 10px; border-radius: 5px; }
QListView#characterList::item:hover { background: #223747; color: #f0f6fa; }
QListView#characterList::item:selected { background: #25483f; color: #91efcf; }
QFrame#stepper { background: #101923; border: 1px solid #354858; border-radius: 7px; }
QFrame#stepper:disabled { background: #15212c; border-color: #2a3b4a; }
QFrame#stepper[editing="true"] { border-color: #6bd5b6; }
QDoubleSpinBox { background: transparent; border: none; padding: 0 3px; color: #e4eaf1;
    selection-background-color: #287b69; selection-color: #ffffff; }
QDoubleSpinBox:disabled { color: #8fa2b4; }
QDoubleSpinBox QLineEdit { background: transparent; border: none; padding: 0; }
QPushButton { background: #233340; border: 1px solid #3b5163; border-radius: 7px;
    padding: 0 16px; font-weight: 600; }
QPushButton:hover { background: #2d4253; border-color: #57758b; }
QPushButton:pressed { background: #192935; border-color: #72dfbd; }
QPushButton:focus { border-color: #72dfbd; }
QPushButton:disabled { background: #192530; color: #667e91; border-color: #2a3b4a; }
QPushButton#start { background: #71dfbb; color: #102b25; border-color: #71dfbb; }
QPushButton#start:hover { background: #94edce; border-color: #94edce; }
QPushButton#start:pressed { background: #50c4a1; border-color: #50c4a1; }
QPushButton#start:disabled { background: #24453f; color: #6c9a8e; border-color: #30564b; }
QPushButton#slotButton { padding: 0; background: #101923; font-weight: 500; }
QPushButton#slotButton:hover { background: #2d4253; }
QPushButton#slotButton:checked { background: #25483f; color: #91efcf; border-color: #71dfbb; }
QPushButton#slotButton:disabled { background: #15212c; color: #8fa2b4; border-color: #2a3b4a; }
QPushButton#slotButton:checked:disabled { background: #24453f; color: #83bda9; border-color: #49796c; }
QPushButton#stop { background: #302b2b; color: #efbaac; border-color: #62453f; }
QPushButton#stop:hover { background: #4a322f; border-color: #9e6458; }
QPushButton#stop:disabled { background: #192530; color: #667e91; border-color: #2a3b4a; }
QPushButton#iconButton { padding: 0; background: transparent; border: 1px solid transparent; border-radius: 5px; }
QPushButton#iconButton:hover { background: #2a3c4b; border-color: #3c5365; }
QPushButton#iconButton:pressed { background: #304e5b; }
QPushButton#iconButton:focus { border-color: #72dfbd; }
QPushButton#closeButton { padding: 0; background: transparent; border: 1px solid transparent; border-radius: 5px; }
QPushButton#closeButton:hover { background: #ad454e; border-color: #ad454e; }
QPushButton#closeButton:pressed { background: #83373e; }
QPushButton#closeButton:focus { border-color: #e8a6ac; }
QTableWidget { background: transparent; alternate-background-color: #172430; border: none;
    gridline-color: #243745; selection-background-color: #25483f; outline: none; }
QTableWidget::item { padding: 4px 9px; border: none; }
QTableWidget::item:selected { color: #dffbef; }
QHeaderView::section { background: #1b2a36; color: #8fa7ba; border: none;
    border-bottom: 1px solid #2b3e4d; padding: 9px; font-size: 12px; font-weight: 400; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 3px 1px; }
QScrollBar::handle:vertical { background: #40596b; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #608094; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { background: #233440; color: #edf5fa; border: 1px solid #4d6b7a; padding: 6px; }
"""


class IconButton(QPushButton):
    def __init__(self, glyph, label, parent=None):
        super().__init__(parent)
        self.glyph = glyph
        self.setObjectName("closeButton" if glyph == "close" else "iconButton")
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFixedSize(38, 34)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.setPen(QPen(QColor("#d4e2ec" if self.isEnabled() else "#496071"), 1.5,
                     Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.glyph in ("minus", "minimize", "plus"):
            p.drawLine(QPointF(-5, 0), QPointF(5, 0))
            if self.glyph == "plus":
                p.drawLine(QPointF(0, -5), QPointF(0, 5))
        elif self.glyph == "close":
            p.drawLine(QPointF(-4.5, -4.5), QPointF(4.5, 4.5))
            p.drawLine(QPointF(4.5, -4.5), QPointF(-4.5, 4.5))
        elif self.glyph == "maximize":
            p.drawRect(QRectF(-5, -5, 10, 10))
        elif self.glyph == "restore":
            p.drawPolyline([QPointF(-2, -5), QPointF(5, -5), QPointF(5, 2)])
            p.drawRect(QRectF(-5, -2, 7, 7))
        elif self.glyph == "refresh":
            p.drawArc(QRectF(-6, -6, 12, 12), 50 * 16, 290 * 16)
            p.drawPolyline([QPointF(6, -6), QPointF(6, -1), QPointF(1, -1)])
        p.end()


class NumberEditor(QDoubleSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.setAlignment(Qt.AlignCenter)
        # Keep +/- availability in sync while typing, including when leaving a
        # boundary. No gameplay setting changes until the user saves/restarts.
        self.setKeyboardTracking(True)
        self.setLocale(QLocale("ru_RU"))
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event):
        event.ignore()

    def validate(self, text, position):
        return super().validate(text.replace(".", ","), position)

    def valueFromText(self, text):
        return super().valueFromText(text.replace(".", ","))


class NumberStepper(QFrame):
    def __init__(self, minimum, maximum, step, decimals, value, label):
        super().__init__()
        self.setObjectName("stepper")
        self.setFixedHeight(42)
        self.setMinimumWidth(180)
        self.editor = NumberEditor(self)
        self.editor.setRange(minimum, maximum)
        self.editor.setDecimals(decimals)
        self.editor.setSingleStep(step)
        self.editor.setSuffix(" с")
        self.editor.setValue(value)
        self.editor.setAccessibleName(label)
        self.editor.installEventFilter(self)
        self.setFocusProxy(self.editor)
        self.minus = IconButton("minus", "Уменьшить: " + label)
        self.plus = IconButton("plus", "Увеличить: " + label)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(0)
        row.addWidget(self.minus)
        row.addWidget(self.editor, 1)
        row.addWidget(self.plus)
        for button, direction in ((self.minus, -1), (self.plus, 1)):
            button.setAutoRepeat(True)
            button.setAutoRepeatDelay(400)
            button.setAutoRepeatInterval(90)
            button.clicked.connect(lambda checked=False, delta=direction: self.step(delta))
        self.editor.valueChanged.connect(self.update_buttons)
        self.update_buttons()

    def step(self, direction):
        self.editor.interpretText()
        self.editor.stepBy(direction)

    def update_buttons(self, *_):
        value = self.editor.value()
        self.minus.setEnabled(value > self.editor.minimum())
        self.plus.setEnabled(value < self.editor.maximum())

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            self.setProperty("editing", event.type() == QEvent.FocusIn)
            self.style().unpolish(self)
            self.style().polish(self)
        return super().eventFilter(watched, event)

    def setValue(self, value):
        self.editor.setValue(value)

    def value(self):
        self.editor.interpretText()
        return self.editor.value()


class CharacterSelect(QComboBox):
    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setFixedHeight(42)
        self.setMaxVisibleItems(7)
        self.setAccessibleName("Персонаж-баффер")
        self.lineEdit().setPlaceholderText("Выберите персонажа или введите имя")
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        view = QListView()
        view.setObjectName("characterList")
        view.setUniformItemSizes(True)
        view.setMouseTracking(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setView(view)
        self.setItemDelegate(QStyledItemDelegate(self))
        view.window().setObjectName("comboPopup")
        view.window().setWindowFlag(Qt.FramelessWindowHint, True)

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#a2b8ca" if self.isEnabled() else "#506779"), 1.5,
                     Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 20, self.height() / 2
        p.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])


class HotbarPicker(QWidget):
    """Select a logical row/slot, never a keyboard event or screen coordinate."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(42)
        self.row = CharacterSelect()
        self.row.setEditable(False)
        self.row.setMinimumContentsLength(5)
        self.row.setFixedWidth(142)
        self.row.setAccessibleName("Строка панели с Ускорением")
        for row in range(1, 6):
            self.row.addItem(f"Строка {row}", row)
        self.slots = QButtonGroup(self)
        self.slots.setExclusive(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addWidget(self.row)
        layout.addSpacing(6)
        for slot in range(1, 11):
            button = QPushButton(str(slot))
            button.setObjectName("slotButton")
            button.setCheckable(True)
            button.setMinimumWidth(32)
            button.setFixedHeight(42)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(f"Ячейка {slot}")
            button.setToolTip(f"Ускорение в ячейке {slot} (счёт слева направо)")
            self.slots.addButton(button, slot)
            layout.addWidget(button, 1)
        self.set_binding(1, 5)

    def set_binding(self, row, slot):
        from .policy import validate_hotbar_binding
        validate_hotbar_binding(row, slot)
        self.row.setCurrentIndex(self.row.findData(row))
        self.slots.button(slot).setChecked(True)

    def binding(self):
        return self.row.currentData(), self.slots.checkedId()


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.setObjectName("titlebar")
        self.setMouseTracking(True)
        self.setFixedHeight(58)
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 0, 12, 0)
        row.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(window.windowIcon().pixmap(QSize(28, 28)))
        brand = QLabel("RFBuffer")
        brand.setObjectName("brand")
        caption = QLabel("Баффы в фоне")
        caption.setObjectName("brandCaption")
        for label in (logo, brand, caption):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(label)
        row.addStretch()
        self.minimize = IconButton("minimize", "Свернуть")
        self.maximize = IconButton("maximize", "Развернуть")
        self.close_button = IconButton("close", "Закрыть и остановить баффер")
        for button in (self.minimize, self.maximize, self.close_button):
            row.addWidget(button)
        self.minimize.clicked.connect(window.showMinimized)
        self.maximize.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)

    def toggle_maximized(self):
        self.owner.showNormal() if self.owner.isMaximized() else self.owner.showMaximized()

    def sync_state(self):
        maximized = self.owner.isMaximized()
        self.maximize.glyph = "restore" if maximized else "maximize"
        label = "Восстановить размер" if maximized else "Развернуть"
        self.maximize.setToolTip(label)
        self.maximize.setAccessibleName(label)
        self.maximize.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.owner.windowHandle():
            self.owner.windowHandle().startSystemMove()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_maximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class FramelessWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self._edge_widget = None
        QApplication.instance().installEventFilter(self)

    def resize_edges(self, position):
        if self.isMaximized() or self.isFullScreen():
            return Qt.Edges()
        edge = Qt.Edges()
        if position.x() < 6:
            edge |= Qt.LeftEdge
        elif position.x() >= self.width() - 6:
            edge |= Qt.RightEdge
        if position.y() < 6:
            edge |= Qt.TopEdge
        elif position.y() >= self.height() - 6:
            edge |= Qt.BottomEdge
        return edge

    def eventFilter(self, watched, event):
        if (event.type() in (QEvent.MouseMove, QEvent.MouseButtonPress)
                and isinstance(watched, QWidget) and watched.window() is self):
            edges = self.resize_edges(self.mapFromGlobal(event.globalPosition().toPoint()))
            if self._edge_widget is not None and self._edge_widget is not watched:
                self._edge_widget.unsetCursor()
                self._edge_widget = None
            if edges:
                diagonal = edges in (Qt.TopEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge)
                other_diagonal = edges in (Qt.TopEdge | Qt.RightEdge, Qt.BottomEdge | Qt.LeftEdge)
                cursor = Qt.SizeFDiagCursor if diagonal else (Qt.SizeBDiagCursor if other_diagonal else
                         (Qt.SizeHorCursor if edges & (Qt.LeftEdge | Qt.RightEdge) else Qt.SizeVerCursor))
                watched.setCursor(cursor)
                self._edge_widget = watched
                if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                    if self.windowHandle() and self.windowHandle().startSystemResize(edges):
                        return True
            elif self._edge_widget is watched:
                watched.unsetCursor()
                self._edge_widget = None
        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, "titlebar"):
            self.titlebar.sync_state()
            self.shell.setProperty("maximized", self.isMaximized())
            self.shell.style().unpolish(self.shell)
            self.shell.style().polish(self.shell)


class ActivityTable(QTableWidget):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.rowCount() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor("#8195a9"))
            p.drawText(self.viewport().rect(), Qt.AlignCenter,
                       "Пока нет новых просьб\nЗдесь появятся запросы и результаты попыток")
