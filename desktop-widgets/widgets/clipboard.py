"""Буфер обмена: последние скопированные тексты, клик — скопировать снова.
История только в памяти: на диск не пишется, после выхода из программы пропадает.
Что менеджеры паролей помечают как секретное, виджет не запоминает."""
from lang import tr
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QApplication

from core import DesktopWidget, config, grid
from widgets import kit

SECRET = 'application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"'  # пометка менеджеров паролей
MAX = 20


class History:
    """Одна история на все копии виджета (превью в каталоге показывает ту же)."""
    items = []     # [(текст, когда)], новые сверху
    started = False

    @classmethod
    def start(cls):
        if cls.started:
            return
        cls.started = True
        QApplication.clipboard().dataChanged.connect(cls.changed)

    @classmethod
    def changed(cls):
        board = QApplication.clipboard()
        mime = board.mimeData()
        if mime is None or not mime.hasText() or mime.hasFormat(SECRET):
            return
        value = mime.text()
        if not value.strip() or len(value) > 200_000:
            return
        cls.items = [(value, time.time())] + [it for it in cls.items if it[0] != value][:MAX - 1]


def ago(sec):
    sec = int(max(0, sec))
    return tr("сейчас") if sec < 10 else tr("{} с").format(sec) if sec < 60 else tr("{} мин").format(sec // 60) \
        if sec < 3600 else tr("{} ч").format(sec // 3600)


class ClipboardWidget(DesktopWidget):
    key = "clipboard"
    title = tr("Буфер")
    description = tr("Что копировал недавно, клик — скопировать снова")
    SHAPES = {"full": (tr("Полный"), grid(2, 1)), "tall": (tr("Высокий"), grid(2, 2))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.cfg.setdefault("hide", False)
        self.rows = {}
        self.clear_rect = None
        self.copied = 0.0
        self.copied_val = None
        self._hover_idx = -1
        self._hover_clear = False
        self.setMouseTracking(True)
        History.start()
        # Qt disconnects this slot even for previews disposed with deleteLater().
        QApplication.clipboard().dataChanged.connect(self.update)
        self.timer = QTimer(self, interval=30 * 1000, timeout=self.update)  # «2 мин» в подписях
        self.timer.start()

    def add_actions(self, menu):
        a = menu.addAction(tr("Скрывать текст"), self.toggle_hide)
        a.setCheckable(True)
        a.setChecked(bool(self.cfg["hide"]))
        menu.addAction(tr("Очистить"), self.clear)

    def toggle_hide(self):
        self.cfg["hide"] = not self.cfg["hide"]
        config.save()
        self.update()

    def clear(self):
        History.items = []
        self.update()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        pos = event.position() / self.scale()
        hi = -1
        for i, (_val, rect) in enumerate(self.rows.items()):
            if rect.contains(pos):
                hi = i
                break
        hc = bool(self.clear_rect is not None and self.clear_rect.contains(pos))
        if hi != self._hover_idx or hc != self._hover_clear:
            self._hover_idx, self._hover_clear = hi, hc
            self.setCursor(Qt.PointingHandCursor if (hi >= 0 or hc) else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self._hover_idx != -1 or self._hover_clear:
            self._hover_idx, self._hover_clear = -1, False
            self.setCursor(Qt.ArrowCursor)
            self.update()

    def click(self, pos):
        if self.clear_rect is not None and self.clear_rect.contains(pos):
            self.clear()
            return True
        for value, rect in self.rows.items():
            if rect.contains(pos):
                QApplication.clipboard().setText(value)
                self.copied = time.time()
                self.copied_val = value
                self.update()
                QTimer.singleShot(1600, self, self.update)
                return True
        return False

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        now = time.time()
        copied_on = (now - self.copied) < 1.5
        items = History.items
        key = (
            tuple((v[:40], len(v), int((now - w) // 10)) for v, w in items[:10]),
            copied_on, self.copied_val if copied_on else None,
            bool(self.cfg.get("hide")), self._hover_idx, self._hover_clear,
        )
        self.paint_layer(key, self._content)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        fg, dim, track = kit.ink(self)
        dark = bool(self.dark)
        now = time.time()
        items = History.items
        copied_on = (now - self.copied) < 1.5
        if copied_on:
            cw = kit.chip(p, r, tr("скопировано"), kit.GREEN, dark)
        else:
            cw = kit.chip(p, r, tr("только в памяти"), kit.GRAY, dark)
        x, w = r.left() + 18, r.width() - 36
        # Inline Clear pill left of status chip when history is non-empty
        self.clear_rect = None
        clear_w = 0.0
        if items:
            lbl = tr("Очистить")
            bw = max(48.0, QFontMetricsF(kit.font(10, "Segoe UI Semibold")).horizontalAdvance(lbl) + 16.0)
            self.clear_rect = QRectF(r.right() - 16 - cw - 6 - bw, r.top() + 15, bw, 20)
            p.setPen(QPen(QColor(255, 255, 255, 55 if self._hover_clear else 28) if dark else QColor(20, 24, 40, 45), 1))
            p.setBrush(QColor(255, 255, 255, 42 if self._hover_clear else 20) if dark else QColor(255, 255, 255, 165 if self._hover_clear else 110))
            p.drawRoundedRect(self.clear_rect, 10, 10)
            kit.text(p, self.clear_rect, lbl, fg if self._hover_clear else dim, 10, "Segoe UI Semibold", Qt.AlignCenter)
            clear_w = bw + 8
        kit.text(p, QRectF(x, r.top() + 14, max(40.0, w - cw - clear_w - 4), 22), tr("Буфер"), fg, 16, "Segoe UI Semibold", elide=True)
        self.rows = {}
        step = 28
        room = int((r.bottom() - 12 - (r.top() + 44)) // step)
        for i, (value, when) in enumerate(items[:room]):
            rect = QRectF(x - 6, r.top() + 44 + i * step, w + 12, step - 4)
            self.rows[value] = rect
            hov = i == self._hover_idx
            just = copied_on and value == self.copied_val
            if just:
                bg = QColor(kit.GREEN.red(), kit.GREEN.green(), kit.GREEN.blue(), 46 if dark else 60)
                rim = QColor(kit.GREEN.red(), kit.GREEN.green(), kit.GREEN.blue(), 135)
            elif hov:
                bg = QColor(255, 255, 255, 34 if dark else 148)
                rim = QColor(255, 255, 255, 52 if dark else 170)
            else:
                bg = QColor(255, 255, 255, 16 if dark else 92)
                rim = QColor(255, 255, 255, 22 if dark else 120)
            p.setPen(QPen(rim, 1))
            p.setBrush(bg)
            p.drawRoundedRect(rect, 9, 9)
            line = " ".join(value.split())
            if self.cfg["hide"]:
                line = "•" * min(14, len(line)) + "  " + tr("{} симв.").format(len(value))
            when_text = ago(now - when)
            kit.text(p, rect.adjusted(10, 0, -58, 0), line, fg, 12, elide=True)
            kit.text(p, rect.adjusted(0, 0, -10, 0), when_text, kit.GREEN if just else dim, 11,
                     align=Qt.AlignRight | Qt.AlignVCenter)
        if not items:
            kit.text(p, QRectF(x, r.top() + 50, w, 44), tr("Скопируй текст — он появится здесь.\nНа диск не сохраняется."), dim, 12,
                     align=Qt.AlignLeft | Qt.AlignTop)
