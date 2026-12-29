"""Быстрые кнопки: заблокировать, выключить экран, ножницы, корзина, параметры — по клику.
Ничего опасного: выключить или перезагрузить компьютер отсюда нельзя."""
from lang import tr
import ctypes
import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen

from core import DesktopWidget, grid, open_uri

BUTTONS = [("lock", tr("Блок"), "#4f8cff", "#2355e0"), ("screen", tr("Экран"), "#556480", "#2c3548"),
           ("snip", tr("Ножницы"), "#ff6b8b", "#d63056"), ("bin", tr("Корзина"), "#38bdf8", "#0e87b5"),
           ("settings", tr("Параметры"), "#8a93a6", "#505766")]


def do(action):
    user32 = ctypes.windll.user32
    if action == "lock":
        user32.LockWorkStation()
    elif action == "screen":  # выключить экран (компьютер работает дальше; мышь или клавиша — включат)
        user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)  # HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER
    elif action == "snip":
        open_uri("ms-screenclip:")
    elif action == "bin":
        open_uri("shell:RecycleBinFolder")
    elif action == "settings":
        open_uri("ms-settings:")


class QuickWidget(DesktopWidget):
    key = "quick"
    title = tr("Быстрые кнопки")
    description = tr("Блок, выключить экран, ножницы, корзина, параметры")
    SHAPES = {"row": (tr("В ряд"), grid(2, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.setMouseTracking(True)
        self.buttons = {}
        self._hover_name = None
        self._pressed_name = None

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        pos = event.position() / self.scale()
        hn = next((n for n, rect in self.buttons.items() if rect.contains(pos)), None)
        if hn != self._hover_name:
            self._hover_name = hn
            self.setCursor(Qt.PointingHandCursor if hn is not None else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self._hover_name is not None:
            self._hover_name = None
            self.setCursor(Qt.ArrowCursor)
            self.update()

    def _release(self):
        self._pressed_name = None
        self.update()

    def click(self, pos):
        for name, rect in self.buttons.items():
            if rect.contains(pos):
                self._pressed_name = name
                self.update()
                QTimer.singleShot(150, self, self._release)
                do(name)
                return True
        return False

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        self.paint_layer((self._hover_name, self._pressed_name), self._content)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card()).adjusted(16, 14, -16, -14)
        dark = bool(self.dark)
        fg = QColor("#ededf0") if dark else QColor("#151517")
        dim = QColor(fg)
        dim.setAlpha(155)
        head = QFont("Segoe UI Semibold")
        head.setPixelSize(15)
        p.setFont(head)
        p.setPen(fg)
        p.drawText(QRectF(r.left(), r.top(), r.width(), 20), Qt.AlignLeft | Qt.AlignVCenter, tr("Быстрые кнопки"))
        col = r.width() / len(BUTTONS)
        side = min(col - 10, 52)
        label = QFont("Segoe UI")
        size = 11
        label.setPixelSize(size)
        while size > 7 and max(QFontMetricsF(label).horizontalAdvance(t) for _, t, _, _ in BUTTONS) > col - 6:
            size -= 1
            label.setPixelSize(size)
        self.buttons = {}
        for i, (name, text, c1, c2) in enumerate(BUTTONS):
            cx = r.left() + col * i + col / 2
            top = r.top() + 22 + (r.height() - 22 - side - 20) / 2
            tile = QRectF(cx - side / 2, top, side, side)
            self.buttons[name] = tile.adjusted(-4, -4, 4, 22)
            hov = name == self._hover_name
            prs = name == self._pressed_name
            draw_t = tile.adjusted(2.5, 2.5, -2.5, -2.5) if prs else (tile.translated(0, -1.5) if hov else tile)
            rad = draw_t.width() * 0.28
            if hov:
                halo = QColor(c1)
                halo.setAlpha(68 if dark else 52)
                p.setPen(Qt.NoPen)
                p.setBrush(halo)
                p.drawRoundedRect(draw_t.adjusted(-3.5, -2.5, 3.5, 4.5), rad + 3, rad + 3)
            g = QLinearGradient(draw_t.topLeft(), draw_t.bottomLeft())
            g.setColorAt(0.0, QColor(c1))
            g.setColorAt(1.0, QColor(c2))
            p.setPen(QPen(QColor(255, 255, 255, 95 if hov else 48), 1.0))
            p.setBrush(g)
            p.drawRoundedRect(draw_t, rad, rad)
            # Subtle top glass sheen
            clip = QPainterPath()
            clip.addRoundedRect(draw_t, rad, rad)
            p.save()
            p.setClipPath(clip)
            sheen = QLinearGradient(draw_t.topLeft(), QPointF(draw_t.left(), draw_t.center().y()))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 68 if hov else 48))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(draw_t.left(), draw_t.top(), draw_t.width(), draw_t.height() * 0.5), sheen)
            p.restore()
            self._glyph(p, name, draw_t.center(), draw_t.width() * 0.42)
            p.setFont(label)
            p.setPen(fg if hov else dim)
            p.drawText(QRectF(cx - col / 2 + 2, tile.bottom() + 4, col - 4, 16), Qt.AlignCenter,
                       QFontMetricsF(label).elidedText(text, Qt.ElideRight, col - 4))

    @staticmethod
    def _glyph(p, name, c, s):
        """Белый рисунок на плитке, в квадрате со стороной s."""
        h = s / 2
        white = QColor("white")
        pen = QPen(white, s * 0.12, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        x, y = c.x(), c.y()
        if name == "lock":  # замок: дужка и корпус
            p.drawArc(QRectF(x - h * 0.55, y - h, h * 1.1, h * 1.2), 0, 180 * 16)
            p.drawLine(QPointF(x - h * 0.55, y - h * 0.4), QPointF(x - h * 0.55, y - h * 0.1))
            p.drawLine(QPointF(x + h * 0.55, y - h * 0.4), QPointF(x + h * 0.55, y - h * 0.1))
            p.setPen(Qt.NoPen)
            p.setBrush(white)
            p.drawRoundedRect(QRectF(x - h * 0.85, y - h * 0.15, h * 1.7, h * 1.15), h * 0.2, h * 0.2)
        elif name == "screen":  # монитор с полумесяцем
            p.drawRoundedRect(QRectF(x - h, y - h * 0.75, 2 * h, h * 1.3), h * 0.15, h * 0.15)
            p.drawLine(QPointF(x - h * 0.4, y + h * 0.9), QPointF(x + h * 0.4, y + h * 0.9))
            moon = QPainterPath()
            moon.addEllipse(QPointF(x, y - h * 0.1), h * 0.35, h * 0.35)
            cut = QPainterPath()
            cut.addEllipse(QPointF(x + h * 0.18, y - h * 0.22), h * 0.3, h * 0.3)
            p.setPen(Qt.NoPen)
            p.setBrush(white)
            p.drawPath(moon.subtracted(cut))
        elif name == "snip":  # ножницы
            p.drawEllipse(QPointF(x - h * 0.45, y + h * 0.55), h * 0.28, h * 0.28)
            p.drawEllipse(QPointF(x + h * 0.45, y + h * 0.55), h * 0.28, h * 0.28)
            p.drawLine(QPointF(x - h * 0.25, y + h * 0.35), QPointF(x + h * 0.55, y - h * 0.9))
            p.drawLine(QPointF(x + h * 0.25, y + h * 0.35), QPointF(x - h * 0.55, y - h * 0.9))
        elif name == "bin":  # корзина: крышка и ведро с полосками
            p.drawLine(QPointF(x - h, y - h * 0.6), QPointF(x + h, y - h * 0.6))
            p.drawLine(QPointF(x - h * 0.3, y - h * 0.85), QPointF(x + h * 0.3, y - h * 0.85))
            body = QPainterPath(QPointF(x - h * 0.75, y - h * 0.45))
            body.lineTo(x - h * 0.55, y + h)
            body.lineTo(x + h * 0.55, y + h)
            body.lineTo(x + h * 0.75, y - h * 0.45)
            p.drawPath(body)
            for dx in (-0.25, 0.25):
                p.drawLine(QPointF(x + dx * h, y - h * 0.2), QPointF(x + dx * h, y + h * 0.7))
        elif name == "settings":  # шестерёнка
            for k in range(8):
                a = k * math.pi / 4
                p.drawLine(QPointF(x + math.cos(a) * h * 0.6, y + math.sin(a) * h * 0.6),
                           QPointF(x + math.cos(a) * h * 0.98, y + math.sin(a) * h * 0.98))
            p.drawEllipse(c, h * 0.62, h * 0.62)
            p.drawEllipse(c, h * 0.22, h * 0.22)
