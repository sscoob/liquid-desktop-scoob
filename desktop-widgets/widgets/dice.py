"""Кубик и монетка: клик — бросок (зажал и потянул — виджет едет). Когда надо решить и не хочется думать."""
from lang import tr
import random

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPen, QRadialGradient

from core import DesktopWidget, config, grid
from widgets import kit

PIPS = {1: [(1, 1)], 2: [(0, 0), (2, 2)], 3: [(0, 0), (1, 1), (2, 2)], 4: [(0, 0), (2, 0), (0, 2), (2, 2)],
        5: [(0, 0), (2, 0), (1, 1), (0, 2), (2, 2)], 6: [(0, 0), (2, 0), (0, 1), (2, 1), (0, 2), (2, 2)]}
FRAMES = 11


class DiceWidget(DesktopWidget):
    key = "dice"
    title = tr("Кубик")
    description = tr("Кубик или монетка: клик — бросок")
    SHAPES = {"tile": (tr("Плитка"), grid(1, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.cfg.setdefault("mode", "dice")
        self.value = random.randint(1, 6) if self.cfg["mode"] == "dice" else random.randint(0, 1)
        self.left = 0
        self.history = []  # последние броски — только в памяти
        self.spin = QTimer(self, interval=55, timeout=self.step)
        self.setCursor(Qt.PointingHandCursor)

    def add_actions(self, menu):
        sub = menu.addMenu(tr("Что бросать"))
        for name, text in (("dice", tr("Кубик")), ("coin", tr("Монетка"))):
            a = sub.addAction(text, lambda n=name: self.set_mode(n))
            a.setCheckable(True)
            a.setChecked(self.cfg["mode"] == name)

    def set_mode(self, name):
        self.cfg["mode"] = name
        config.save()
        self.history = []
        self.value = random.randint(1, 6) if name == "dice" else random.randint(0, 1)
        self.update()

    def tap(self, pos):
        """Короткий клик — бросок. Не click(): тот съедает нажатие, и виджет нельзя перетащить."""
        self.left = FRAMES
        self.spin.start()

    def step(self):
        self.left -= 1
        self.value = random.randint(1, 6) if self.cfg["mode"] == "dice" else 1 - self.value
        if self.left <= 0:
            self.spin.stop()
            if self.cfg["mode"] == "coin":  # чередование кадрами не должно решать исход
                self.value = random.randint(0, 1)
            self.history = (self.history + [self.value])[-4:]
        self.update()

    def push_interval(self):
        return 60 if self.left > 0 else 1000

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        key = (self.cfg["mode"], self.value, self.left, tuple(self.history))
        self.paint_layer(key, self._content)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card()).adjusted(16, 14, -16, -14)
        fg, dim, track = kit.ink(self)
        dark = bool(self.dark)
        coin = self.cfg["mode"] == "coin"
        side = min(60, r.height() * 0.45)
        wobble = (self.left % 3 - 1) * 3 if self.left else 0
        box = QRectF(r.right() - side + wobble, r.top(), side, side)
        # Soft luminous ambient glow behind die / coin
        glow_c = QColor("#ffd86b") if coin else (QColor("#ff5a5f") if self.value == 1 else kit.ACCENT)
        glow = QRadialGradient(box.center(), side * 0.85)
        glow.setColorAt(0.0, QColor(glow_c.red(), glow_c.green(), glow_c.blue(), 68 if dark else 45))
        glow.setColorAt(1.0, QColor(glow_c.red(), glow_c.green(), glow_c.blue(), 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(box.center(), side * 0.82, side * 0.82)
        if coin:
            grad = QLinearGradient(box.topLeft(), box.bottomLeft())
            grad.setColorAt(0, QColor("#ffe388"))
            grad.setColorAt(1, QColor("#d98f16"))
            p.setPen(QPen(QColor("#b97a10"), 1.8))
            p.setBrush(grad)
            squeeze = abs(self.left % 4 - 2) / 2 if self.left else 1
            p.drawEllipse(box.center(), side / 2 * max(0.15, squeeze), side / 2)
            if not self.left:
                p.setPen(QPen(QColor(120, 75, 0, 150), 1.8))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(box.center(), side / 2 - 7, side / 2 - 7)
                kit.text(p, box, tr("О") if self.value else tr("Р"), QColor("#7a4b00"), 28, "Bahnschrift SemiBold", Qt.AlignCenter)
            result = tr("Орёл") if self.value else tr("Решка")
        else:
            p.setPen(QPen(QColor(255, 255, 255, 200), 1.2))
            grad = QLinearGradient(box.topLeft(), box.bottomLeft())
            grad.setColorAt(0, QColor("#ffffff"))
            grad.setColorAt(1, QColor("#cfd5e0"))
            p.setBrush(grad)
            p.drawRoundedRect(box, 16, 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#e5484d") if self.value == 1 else QColor("#1b1f29"))
            step = side / 4
            pip = 7.5 if self.value == 1 else 5.8
            for cx, cy in PIPS[max(1, min(6, self.value))]:
                p.drawEllipse(QPointF(box.left() + step * (cx + 1), box.top() + step * (cy + 1)), pip, pip)
            result = str(self.value)
        kit.text(p, QRectF(r.left(), r.top(), r.width() - side - 6, 20), tr("Монетка") if coin else tr("Кубик"), fg, 15,
                 "Segoe UI Semibold", elide=True)
        room = r.width() - side - 6
        value, size = "…" if self.left else result, 26
        while size > 16 and QFontMetricsF(kit.font(size, "Bahnschrift SemiBold")).horizontalAdvance(value) > room:
            size -= 1
        kit.text(p, QRectF(r.left(), r.top() + 26, room, 32), value, fg, size, "Bahnschrift SemiBold")
        kit.text(p, QRectF(r.left(), r.top() + 56, r.width() - side, 14), tr("50 на 50") if coin else tr("из 6"), dim, 11)
        # Compact glass history pill bar
        hist_r = QRectF(r.left(), r.bottom() - 38, r.width(), 20)
        p.setPen(QPen(QColor(255, 255, 255, 24 if dark else 115), 1))
        p.setBrush(QColor(255, 255, 255, 14 if dark else 84))
        p.drawRoundedRect(hist_r, 10, 10)
        names = [(tr("Орёл") if v else tr("Решка")) if coin else str(v) for v in self.history[-4:]]
        kit.text(p, hist_r.adjusted(8, 0, -8, 0), " · ".join(reversed(names)) if names else tr("ещё не бросали"),
                 fg if names else dim, 11, "Segoe UI Semibold", Qt.AlignCenter, elide=True)
        kit.text(p, QRectF(r.left(), r.bottom() - 16, r.width(), 16), tr("клик — бросок"), dim, 10, align=Qt.AlignCenter)
