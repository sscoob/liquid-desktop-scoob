"""Стрелочные часы: круглый циферблат на стекле, плавная синяя секундная стрелка."""
import skins
from lang import tr
import math
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient

from core import DesktopWidget, activity, grid, open_uri
from widgets import tz

BLUE = skins.ACCENT


class AnalogClockWidget(DesktopWidget):
    key = "analog"
    title = tr("Циферблат")
    description = tr("Стрелочные часы, плавная секундная")
    SHAPES = {"classic": (tr("Классика"), grid(1, 1)), "minimal": (tr("Минимал"), grid(1, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.face, self.face_key = None, None  # кэш циферблата
        self.tick = QTimer(self, interval=1000, timeout=self.on_tick, timerType=Qt.PreciseTimer)
        self.tick.start()

    def double_click(self):
        open_uri("ms-clock:")

    def add_actions(self, menu):
        tz.add_menu(menu, self)

    def push_interval(self):
        return 33 if activity.mode == "desktop" else 1000

    def on_tick(self):
        interval = 33 if activity.mode == "desktop" and self.isVisible() else 1000
        if self.tick.interval() != interval:
            self.tick.setInterval(interval)
        if not activity.covered(self):  # закрыт окном или игрой — кадр не нужен (откроют — нарисуется сам)
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        c = r.center()
        R = min(r.width(), r.height()) / 2 - 14
        dark = bool(self.dark)
        fg = QColor("#ededf0") if dark else QColor("#151517")
        # циферблат не меняется — рисуем его в картинку один раз, каждый кадр только стрелки
        key = (self.card().size(), dark, self.devicePixelRatioF(), self.shape(), skins.version)  # тема — цвет акцента
        if key != self.face_key:
            self.face_key = key
            dpr = self.devicePixelRatioF()
            self.face = QPixmap(int(r.width() * dpr), int(r.height() * dpr))
            self.face.setDevicePixelRatio(dpr)
            self.face.fill(Qt.transparent)
            fp = QPainter(self.face)
            fp.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            self._face(fp, QPointF(r.width() / 2, r.height() / 2), R, fg, self.shape())
            fp.end()
        p.drawPixmap(r.topLeft(), self.face)
        self._hands(p, c, R, dark, fg, tz.now(self.cfg))

    @staticmethod
    def _face(p, c, R, fg, shape):
        dark = fg.lightness() > 128
        # Subtle recessed watch dial depth + thin brushed metallic bezel ring (cached once per size/theme)
        dial = QRadialGradient(QPointF(c.x() - R * 0.2, c.y() - R * 0.25), R * 1.15)
        dial.setColorAt(0.0, QColor(255, 255, 255, 18 if dark else 72))
        dial.setColorAt(0.75, QColor(0, 0, 0, 14 if dark else 10))
        dial.setColorAt(1.0, QColor(0, 0, 0, 42 if dark else 26))
        p.setPen(Qt.NoPen)
        p.setBrush(dial)
        p.drawEllipse(c, R + 3.5, R + 3.5)
        bezel = QLinearGradient(QPointF(c.x() - R, c.y() - R), QPointF(c.x() + R, c.y() + R))
        bezel.setColorAt(0.0, QColor(255, 255, 255, 95 if dark else 190))
        bezel.setColorAt(0.5, QColor(255, 255, 255, 22 if dark else 65))
        bezel.setColorAt(1.0, QColor(255, 255, 255, 65 if dark else 130))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(bezel, 1.2))
        p.drawEllipse(c, R + 3.5, R + 3.5)

        # 60 рисок, часовые длиннее; «Минимал» — только 12 часовых точек, без цифр
        for i in range(60):
            a = i * math.pi / 30
            major = i % 5 == 0
            if shape == "minimal":
                if major:
                    color = QColor(fg)
                    color.setAlpha(255 if i % 15 == 0 else 150)
                    p.setPen(Qt.NoPen)
                    p.setBrush(color)
                    dot = 4.2 if i % 15 == 0 else 2.8
                    p.drawEllipse(QPointF(c.x() + math.sin(a) * (R - 6), c.y() - math.cos(a) * (R - 6)), dot, dot)
                continue
            color = QColor(fg)
            color.setAlpha(235 if major else 78)
            p.setPen(QPen(color, 2.4 if major else 1.1, Qt.SolidLine, Qt.RoundCap))
            inner = R - (11.5 if major else 5.5)
            p.drawLine(QPointF(c.x() + math.sin(a) * inner, c.y() - math.cos(a) * inner),
                       QPointF(c.x() + math.sin(a) * R, c.y() - math.cos(a) * R))
        if shape == "minimal":
            return
        # цифры 12, 3, 6, 9
        f = QFont("Bahnschrift SemiBold")
        f.setPixelSize(int(R * 0.24))
        p.setFont(f)
        p.setPen(fg)
        for n, a in ((12, 0), (3, 90), (6, 180), (9, 270)):
            rad = math.radians(a)
            pos = QPointF(c.x() + math.sin(rad) * R * 0.68, c.y() - math.cos(rad) * R * 0.68)
            p.drawText(QRectF(pos.x() - 20, pos.y() - 14, 40, 28), Qt.AlignCenter, str(n))

    @staticmethod
    def _hands(p, c, R, dark, fg, now):
        s = now.second + now.microsecond / 1e6
        m = now.minute + s / 60
        h = now.hour % 12 + m / 60
        shadow = QColor(0, 0, 0, 75)

        def baton(angle, length, width):
            p.save()
            p.translate(c)
            p.rotate(angle)
            p.setPen(QPen(shadow, width + 1.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(1.2, 2.0), QPointF(1.2, -length + 2.0))
            p.setPen(QPen(fg, width, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(0, 0), QPointF(0, -length))
            # Subtle luminous inset strip along baton hand
            lume = QColor(255, 255, 255, 115) if dark else QColor(255, 255, 255, 160)
            p.setPen(QPen(lume, max(1.1, width * 0.30), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(0, -length * 0.28), QPointF(0, -length * 0.88))
            p.restore()

        baton(h * 30, R * 0.50, 5.8)
        baton(m * 6, R * 0.78, 3.9)
        # Glowing sweeping accent second hand with counterbalance tail
        p.save()
        p.translate(c)
        p.rotate(s * 6)
        glow = QColor(BLUE)
        glow.setAlpha(72)
        p.setPen(QPen(glow, 4.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(0, R * 0.18), QPointF(0, -R * 0.90))
        p.setPen(QPen(BLUE, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(0, R * 0.18), QPointF(0, -R * 0.90))
        p.restore()
        # Jeweled center cap
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BLUE.red(), BLUE.green(), BLUE.blue(), 65))
        p.drawEllipse(c, 8.2, 8.2)
        p.setBrush(BLUE)
        p.drawEllipse(c, 5.6, 5.6)
        p.setBrush(QColor("#1d1d22") if dark else QColor("white"))
        p.drawEllipse(c, 2.4, 2.4)
