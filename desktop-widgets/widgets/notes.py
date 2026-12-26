from lang import tr
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout

from core import DesktopWidget, config


class NotesWidget(DesktopWidget):
    keyboard_input = True  # в рабочем столе (app.desktop_child) нужен свой фокус для поля ввода
    key = "notes"
    title = tr("Заметки")
    description = tr("Записка, сохраняется сама")
    # высота в ячейках сетки (ширина всегда 2): правый клик → «Вид»
    SHAPES = {"normal": (tr("Обычные"), 2), "long": (tr("Длинные"), 3), "xlong": (tr("Очень длинные"), 4)}

    def __init__(self, **kw):
        super().__init__(**kw)
        self._lay = lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        self.head = QLabel(tr("Заметки"))
        self.head.setFixedHeight(22)
        self.head.setStyleSheet("font-size: 16px; font-weight: 600;")
        lay.addWidget(self.head)
        self.edit = QPlainTextEdit(self.cfg.get("text", ""))
        self.edit.setPlaceholderText(tr("Пиши здесь…"))
        lay.addWidget(self.edit)
        # сохраняем через полсекунды после последнего нажатия
        self.save_timer = QTimer(self, singleShot=True, interval=500, timeout=self.save)
        self.edit.textChanged.connect(self.save_timer.start)
        self.apply_shape()

    def apply_layout_scale(self):
        k = self.scale()
        self._lay.setContentsMargins(round(18 * k), round(14 * k), round(18 * k), round(14 * k))
        self.head.setFixedHeight(max(16, round(22 * k)))
        self.head.setStyleSheet(f"font-size: {max(11, round(16 * k))}px; font-weight: 600;")
        self.edit.setStyleSheet(f"font-size: {max(10, round(14 * k))}px; padding: {max(4, round(6 * k))}px;")
        super().apply_layout_scale()

    def apply_shape(self):
        self._grid_cols, self._grid_min = 2, self.SHAPES[self.shape()][1]
        self.apply_layout_scale()

    def sync_preview(self):
        text = self.cfg.get("text", "")
        if text != self.edit.toPlainText():
            self.edit.blockSignals(True)
            self.edit.setPlainText(text)
            self.edit.blockSignals(False)

    def save(self):
        self.cfg["text"] = self.edit.toPlainText()
        config.save()

    def closeEvent(self, event):
        self.save()
        super().closeEvent(event)
