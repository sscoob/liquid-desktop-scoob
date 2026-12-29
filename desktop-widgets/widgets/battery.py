"""Батарея: заряд ноутбука, статус питания, оставшееся время и мини-график разряда/заряда.
Работает через Win32 GetSystemPowerStatus (нулевые зависимости, ~0.00% CPU)."""
from collections import deque
import ctypes
from ctypes import wintypes as wt

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

from core import DesktopWidget, activity, grid, open_uri
from lang import tr
from widgets import kit


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wt.DWORD),
        ("BatteryFullLifeTime", wt.DWORD),
    ]


_k32 = ctypes.windll.kernel32
_k32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(_SYSTEM_POWER_STATUS)]
_k32.GetSystemPowerStatus.restype = wt.BOOL


def read_power():
    """Return power dict via Win32 GetSystemPowerStatus."""
    st = _SYSTEM_POWER_STATUS()
    if not _k32.GetSystemPowerStatus(ctypes.byref(st)):
        return None
    no_bat = bool(st.BatteryFlag & 128) or st.BatteryLifePercent > 100
    life = int(st.BatteryLifeTime)
    return {
        "has_battery": not no_bat,
        "plugged": st.ACLineStatus == 1,
        "charging": bool(st.BatteryFlag & 8),
        "percent": 100 if no_bat else int(st.BatteryLifePercent),
        "saver": bool(st.SystemStatusFlag & 1),
        "life_secs": life if (not no_bat and 0 < life < 0xFFFFFFFF) else None,
    }


def fmt_remaining(secs):
    if not secs or secs < 60:
        return ""
    mins = secs // 60
    hrs, rem = divmod(mins, 60)
    if hrs:
        return tr("{} ч {} м").format(hrs, rem)
    return tr("{} мин").format(rem)


class BatteryWidget(DesktopWidget):
    key = "battery"
    title = tr("Батарея")
    description = tr("Заряд ноутбука, статус питания и оставшееся время")
    SHAPES = {"full": (tr("Полный"), grid(2, 1)), "ring": (tr("Кольцо"), grid(1, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.power = read_power()
        self.history = deque(maxlen=24)
        if self.power and self.power["has_battery"]:
            self.history.append(self.power["percent"])
        self.timer = QTimer(self, interval=10_000, timeout=self.poll)
        self.timer.start()

    def add_actions(self, menu):
        menu.addAction(tr("Обновить"), self.poll)
        menu.addAction(tr("Параметры питания"), lambda: open_uri("ms-settings:powersleep"))

    def double_click(self):
        open_uri("ms-settings:powersleep")

    def poll(self):
        if activity.paused(self):
            return
        cur = read_power()
        if cur != self.power:
            self.power = cur
            if cur and cur["has_battery"] and (not self.history or self.history[-1] != cur["percent"]):
                self.history.append(cur["percent"])
            self.update()
        elif cur and cur["has_battery"] and len(self.history) < 2:
            self.history.append(cur["percent"])

    def _status(self):
        p = self.power
        if not p:
            return tr("нет данных"), kit.GRAY
        if not p["has_battery"]:
            return tr("от сети"), kit.ACCENT
        pct = p["percent"]
        if p["plugged"]:
            return (tr("заряжено") if pct >= 100 else tr("зарядка")), kit.GREEN
        if pct <= 15:
            return tr("мало"), kit.RED
        if pct <= 25:
            return tr("низкий"), kit.AMBER
        if p["saver"]:
            return tr("экономия"), kit.AMBER
        return tr("батарея"), kit.GREEN

    def paintEvent(self, event):
        super().paintEvent(event)
        p = self.power or {}
        key = (
            p.get("has_battery"), p.get("plugged"), p.get("charging"),
            p.get("percent"), p.get("saver"),
            (p.get("life_secs") or 0) // 60,
            tuple(self.history), self.shape(),
        )
        self.paint_layer(key, self._content)

    def _draw_bolt(self, p, c, size, color):
        s = size
        bolt = QPainterPath(QPointF(c.x() + s * 0.24, c.y() - s))
        for dx, dy in ((-0.62, 0.10), (-0.06, 0.10), (-0.24, 1.0), (0.62, -0.10), (0.06, -0.10)):
            bolt.lineTo(QPointF(c.x() + s * dx, c.y() + s * dy))
        bolt.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(bolt)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        fg, dim, track = kit.ink(self)
        dark = bool(self.dark)
        pw = self.power
        label, color = self._status()
        pct = pw["percent"] if pw else 0
        plugged = bool(pw and pw["plugged"])
        has_bat = bool(pw and pw["has_battery"])

        c, R, tile = kit.ring_tile(r)
        # Atmospheric radial halo behind battery ring
        glow = QRadialGradient(c, R * 1.35)
        gc = QColor(color)
        gc.setAlpha(46 if dark else 30)
        glow.setColorAt(0.0, gc)
        glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, R * 1.25, R * 1.25)

        kit.ring(p, c, R, (pct / 100.0) if pw else 0.0, color, track, color2=color.lighter(132))
        if has_bat:
            big = f"{pct}%"
            kit.text(p, QRectF(c.x() - R, c.y() - R * 0.36, 2 * R, R * 0.56), big, fg,
                     int(R * 0.48), "Bahnschrift SemiBold", Qt.AlignCenter)
            if plugged:
                self._draw_bolt(p, QPointF(c.x(), c.y() + R * 0.42), R * 0.22, color.lighter(118) if dark else color.darker(135))
            else:
                kit.text(p, QRectF(c.x() - R, c.y() + R * 0.22, 2 * R, 16),
                         tr("эконом") if (pw and pw["saver"]) else "DC", dim, 10, "Segoe UI Semibold", Qt.AlignCenter)
        else:
            kit.ring_label(p, c, R, "AC", tr("сеть"), fg, dim)

        if self.shape() == "ring":
            return

        x = tile.right() + 14
        w = r.right() - 16 - x
        cw = kit.chip(p, r, label, color, dark)
        kit.text(p, QRectF(x, r.top() + 14, max(40.0, w - cw - 6), 22), tr("Батарея"), fg, 16, "Segoe UI Semibold", elide=True)

        if not pw:
            sub1 = tr("Статус недоступен")
            sub2 = ""
        elif not has_bat:
            sub1 = tr("Питание от сети")
            sub2 = tr("Аккумулятор не обнаружен")
        elif plugged:
            sub1 = tr("Полный заряд") if pct >= 100 else tr("Заряжается от сети")
            sub2 = tr("Режим экономии вкл.") if pw["saver"] else tr("Питание от адаптера AC")
        else:
            rem = fmt_remaining(pw.get("life_secs"))
            sub1 = tr("Осталось {}").format(rem) if rem else tr("Работа от батареи")
            sub2 = tr("Экономия энергии активна") if pw["saver"] else tr("Обычный режим питания")

        kit.text(p, QRectF(x, r.top() + 40, w, 18), sub1, fg, 13, "Segoe UI Semibold", elide=True)
        kit.text(p, QRectF(x, r.top() + 58, w, 15), sub2, dim, 11, elide=True)

        # Bottom glass pill: live level trend sparkline or status pills
        box = QRectF(x, r.bottom() - 48, w, 34)
        p.setPen(QPen(QColor(255, 255, 255, 26 if dark else 128), 1))
        p.setBrush(QColor(255, 255, 255, 16 if dark else 94))
        p.drawRoundedRect(box, 10, 10)
        pts = list(self.history)
        if len(pts) >= 2:
            inner = box.adjusted(8, 6, -8, -6)
            path = QPainterPath()
            fill = QPainterPath()
            step = inner.width() / max(1, len(pts) - 1)
            for i, v in enumerate(pts):
                px = inner.left() + i * step
                py = inner.bottom() - inner.height() * (max(0, min(100, v)) / 100.0)
                if i == 0:
                    path.moveTo(px, py)
                    fill.moveTo(px, inner.bottom())
                    fill.lineTo(px, py)
                else:
                    path.lineTo(px, py)
                    fill.lineTo(px, py)
            fill.lineTo(inner.left() + (len(pts) - 1) * step, inner.bottom())
            fill.closeSubpath()
            fg_g = QLinearGradient(0, inner.top(), 0, inner.bottom())
            fg_g.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), 85 if dark else 70))
            fg_g.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(fg_g)
            p.drawPath(fill)
            p.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            lx = inner.left() + (len(pts) - 1) * step
            ly = inner.bottom() - inner.height() * (max(0, min(100, pts[-1])) / 100.0)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(lx, ly), 2.8, 2.8)
        else:
            kit.text(p, box.adjusted(10, 0, -10, 0),
                     tr("AC · {}%").format(pct) if plugged else tr("DC · {}%").format(pct),
                     dim, 11, "Segoe UI Semibold", Qt.AlignLeft | Qt.AlignVCenter)
            kit.text(p, box.adjusted(10, 0, -10, 0),
                     tr("клик×2 — питание"), dim, 10, align=Qt.AlignRight | Qt.AlignVCenter)
