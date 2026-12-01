"""Per-buff switches and editable bilingual request presets."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel, QLineEdit, QPushButton, QWidget

from .buffs import BUFFS, BuffRule


class BuffSettings(QWidget):
    def __init__(self):
        super().__init__()
        self.enabled, self.words, self.availability = {}, {}, {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("Бафф"), 0, 0)
        grid.addWidget(QLabel("Слова в чате · RU / EN"), 0, 1)
        grid.setColumnStretch(1, 1)
        for row, buff in enumerate(BUFFS, 1):
            enabled = QCheckBox(buff.name)
            enabled.setChecked(True)
            enabled.setToolTip(buff.group)
            enabled.setMinimumWidth(165)
            words = QLineEdit()
            self._set_words(words, buff.keywords)
            words.setMinimumHeight(34)
            words.setAccessibleName("Слова-просьбы: " + buff.name)
            words.setToolTip("Слова через запятую; регистр не важен")
            preset = QPushButton("Пресет")
            preset.setObjectName("presetButton")
            preset.setCursor(Qt.PointingHandCursor)
            preset.setToolTip("Вернуть русские и английские слова для «" + buff.name + "»")
            preset.setFixedSize(72, 34)
            preset.clicked.connect(lambda _checked=False, field=words, terms=buff.keywords: self._set_words(field, terms))
            status = QLabel("")
            status.setObjectName("muted")
            status.setMinimumWidth(75)
            grid.addWidget(enabled, row, 0)
            grid.addWidget(words, row, 1)
            grid.addWidget(preset, row, 2)
            grid.addWidget(status, row, 3)
            self.enabled[buff.id], self.words[buff.id], self.availability[buff.id] = enabled, words, status

    @staticmethod
    def _set_words(field, terms):
        field.setText(", ".join(terms))
        field.setCursorPosition(0)

    def load(self, rules):
        rules = {rule.id: rule for rule in rules}
        for buff in BUFFS:
            rule = rules.get(buff.id, BuffRule(buff.id, enabled=False))
            self.enabled[buff.id].setChecked(rule.enabled)
            self._set_words(self.words[buff.id], rule.keywords)

    def rules(self, *, spellbook=True):
        return tuple(BuffRule(buff.id, self.enabled[buff.id].isChecked() and (spellbook or buff.id == "speed"),
                              tuple(w.strip() for w in self.words[buff.id].text().split(",") if w.strip()))
                     for buff in BUFFS)

    def show_availability(self, available=None):
        for buff in BUFFS:
            data = (available or {}).get(buff.id)
            text = "" if available is None else (
                "нет умения" if data is None else "не изучен" if not data.get("level", 0) else "ур. " + str(data["level"]))
            self.availability[buff.id].setText(text)
