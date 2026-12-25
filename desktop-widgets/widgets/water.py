"""Вода за день: кольцо прогресса, «+ стакан» / «−», график за неделю. Каждый день — с нуля."""
import math
import skins
from lang import tr
from datetime import date, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen

from core import DesktopWidget, config, grid
from widgets import kit

BLUE, CYAN = skins.ACCENT, skins.ACCENT2
GLASS_ML = 250
DAYS = [tr("пн"), tr("вт"), tr("ср"), tr("чт"), tr("пт"), tr("сб"), tr("вс")]


class WaterWidget(DesktopWidget):
    key = "water"
    title = tr("Вода")
    description = tr("Сколько выпил за день, график недели")
    SHAPES = {"full": (tr("Полный"), grid(2, 1)), "ring": (tr("Кольцо"), grid(1, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.cfg.setdefault("goal", 8)
        self.cfg.setdefault("days", {})
        self.buttons = {}
        self._hovered = None
        self.setMouseTracking(True)

    def today(self):
        return self.cfg["days"].get(date.today().isoformat(), 0)

    def add(self, n):
        key = date.today().isoformat()
        self.cfg["days"][key] = max(0, min(30, self.today() + n))
        # храним только последние 2 недели
        keep = {(date.today() - timedelta(days=i)).isoformat() for i in range(14)}
        self.cfg["days"] = {k: v for k, v in self.cfg["days"].items() if k in keep}
        config.save()
        self.update()

    def click(self, pos):
        for name, rect in self.buttons.items():
            if rect.contains(pos):
                self.add(1 if name == "plus" else -1)
                return True
        return False

    def wheelEvent(self, event):
        self.add(1 if event.angleDelta().y() > 0 else -1)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self._drag is not None:
            return
        pos = event.position() / self.scale()
        hit = next((name for name, rect in self.buttons.items() if rect.contains(pos)), None)
        if hit != self._hovered:
            self._hovered = hit
            self.setCursor(Qt.PointingHandCursor if hit is not None else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self._hovered is not None:
            self._hovered = None
            self.unsetCursor()
            self.update()

    def add_actions(self, menu):
        sub = menu.addMenu(tr("Норма в день"))
        for g in (6, 8, 10, 12):
            a = sub.addAction(tr("{} стаканов ({:g} л)").format(g, g * GLASS_ML / 1000), lambda g=g: self.set_goal(g))
            a.setCheckable(True)
            a.setChecked(self.cfg["goal"] == g)

    def set_goal(self, g):
        self.cfg["goal"] = g
        config.save()
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        dark = bool(self.dark)
        fg = QColor("#ededf0") if dark else QColor("#151517")
        dim = QColor(fg)
        dim.setAlpha(140)
        n, goal = self.today(), self.cfg["goal"]
        frac = min(1.0, n / goal)

        # слева: кольцо с каплей, 12 рисками и счётом
        c, R, tile = kit.ring_tile(r)
        track = QColor(fg)
        track.setAlpha(30)
        for i in range(12):
            ang = math.radians(i * 30 - 90)
            tk = QColor(fg)
            tk.setAlpha(55 if i % 3 == 0 else 28)
            p.setPen(QPen(tk, 1.3 if i % 3 == 0 else 1.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c.x() + math.cos(ang) * (R + 7.5), c.y() + math.sin(ang) * (R + 7.5)),
                       QPointF(c.x() + math.cos(ang) * (R + 10.5), c.y() + math.sin(ang) * (R + 10.5)))
        kit.ring(p, c, R, frac, CYAN, track, 12, BLUE)
        self._drop(p, QPointF(c.x(), c.y() - R * 0.64), R * 0.19)
        big = QFont("Bahnschrift SemiBold")
        big.setPixelSize(int(R * 0.5))
        p.setFont(big)
        p.setPen(fg)
        p.drawText(QRectF(c.x() - R, c.y() - R * 0.12, 2 * R, R * 0.55), Qt.AlignCenter, f"{n}/{goal}")
        tiny = QFont("Segoe UI")
        tiny.setPixelSize(11)
        p.setFont(tiny)
        p.setPen(dim)
        p.drawText(QRectF(c.x() - R, c.y() + R * 0.42, 2 * R, 16), Qt.AlignCenter, tr("стаканов"))
        if self.shape() == "ring":  # только кольцо: клик по нему — «+ стакан», колесо — ±
            self.buttons = {"plus": tile}
            return

        # справа: чип, главное, кнопки, неделя
        x = tile.right() + 16
        w = r.right() - 16 - x
        done = n >= goal
        chip = tr("норма есть") if done else tr("пей воду")
        color = kit.GREEN if done else BLUE
        cw = kit.chip(p, r, chip, color, dark)
        kit.text(p, QRectF(x, r.top() + 14, w - cw - 6, 22), tr("Вода"), fg, 16, "Segoe UI Semibold", elide=True)
        ml = n * GLASS_ML
        kit.text(p, QRectF(x, r.top() + 40, w, 20),
                 tr("{:g} л из {:g} л").format(ml / 1000, goal * GLASS_ML / 1000), fg, 14, "Segoe UI Semibold")
        rest = max(0, goal - n) * GLASS_ML
        kit.text(p, QRectF(x, r.top() + 60, w, 16),
                 tr("на сегодня всё") if done else tr("ещё {} мл · стакан {} мл").format(rest, GLASS_ML), dim, 11)

        # кнопки: «−» и «+ стакан» со стеклянным блеском и наведением
        minus = QRectF(x, r.top() + 84, 34, 30)
        plus = QRectF(minus.right() + 8, minus.top(), 98, 30)
        self.buttons = {"minus": minus, "plus": plus}
        kit.button(p, minus, "−", fg, dark, size=15, hover=self._hovered == "minus")
        kit.button(p, plus, tr("+ стакан"), fg, dark, color=BLUE, size=11, hover=self._hovered == "plus")

        # неделя: градиентные столбики, сегодняшний — со свечением
        bars = QRectF(x, minus.bottom() + 6, w, r.bottom() - 8 - minus.bottom() - 6)
        bw = bars.width() / 7
        for i in range(7):
            d = date.today() - timedelta(days=6 - i)
            v = self.cfg["days"].get(d.isoformat(), 0)
            h = max(3.5, (bars.height() - 14) * min(1, v / goal))
            br = QRectF(bars.left() + i * bw + bw * 0.22, bars.bottom() - 14 - h, bw * 0.56, h)
            p.setPen(Qt.NoPen)
            if i == 6:
                glow = QColor(BLUE)
                glow.setAlpha(60)
                p.setBrush(glow)
                p.drawRoundedRect(br.adjusted(-1.5, -1.5, 1.5, 1.0), 3.5, 3.5)
                bg = QLinearGradient(br.bottomLeft(), br.topLeft())
                bg.setColorAt(0.0, BLUE)
                bg.setColorAt(1.0, CYAN)
                p.setBrush(bg)
            else:
                col = QColor(BLUE if v >= goal else fg)
                col.setAlpha(155 if v >= goal else 70)
                p.setBrush(col)
            p.drawRoundedRect(br, 2.5, 2.5)
            p.setPen(fg if i == 6 else dim)
            tf = QFont("Segoe UI Semibold" if i == 6 else "Segoe UI")
            tf.setPixelSize(9)
            p.setFont(tf)
            p.drawText(QRectF(bars.left() + i * bw, bars.bottom() - 12, bw, 12), Qt.AlignCenter, DAYS[d.weekday()])

    @staticmethod
    def _drop(p, top, s):
        """Капля воды с бликом: вершина в top, ширина ~2s."""
        path = QPainterPath()
        path.moveTo(top)
        path.cubicTo(QPointF(top.x() + s * 1.2, top.y() + s * 1.2), QPointF(top.x() + s, top.y() + s * 2.4),
                     QPointF(top.x(), top.y() + s * 2.4))
        path.cubicTo(QPointF(top.x() - s, top.y() + s * 2.4), QPointF(top.x() - s * 1.2, top.y() + s * 1.2), top)
        grad = QLinearGradient(top, QPointF(top.x(), top.y() + s * 2.4))
        grad.setColorAt(0.0, CYAN.lighter(120))
        grad.setColorAt(1.0, BLUE)
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawPath(path)
        p.setBrush(QColor(255, 255, 255, 130))
        p.drawEllipse(QPointF(top.x() - s * 0.28, top.y() + s * 1.35), s * 0.18, s * 0.34)
