"""Раздел «Остров» в виде «Б» (набросок Island.dc.html): слева — что показывать на острове (события и
AI-помощники, у каждой строки свой переключатель), по центру — главный переключатель «Показывать остров» и сцена
с капсулой (свёрнутой и развёрнутой): содержимое нарисовано кодом самого острова, стекло — в цвете текущей темы;
справа — карточки настроек.

Вся логика — старая (sections.IslandPage): наследуемся, он создаёт контролы и подключает сигналы, а здесь
готовые контролы перекладываются в новую раскладку. Сцена — только картинка: показывает выбранный пункт."""
import json
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

import icons
import skins
from core import GlassFrame
from lang import LANG, tr
from pagekit import Head, Stage, ThreePane, group_label, ListRow, option_row, options_card
from sections import IslandPage

QMAX = 16777215  # QWIDGETSIZE_MAX: снять старую фиксированную ширину ползунков

# цвета плиток в списке (верх, низ градиента)
TILES = {"calls": ("#4CD964", "#1FA34A"), "notifications": ("#5AB8FF", "#2C7BEA"),
         "privacy": ("#FFA24C", "#F2742D"), "layout_toast": ("#8A6CFF", "#5B3FE0"),
         "battery_toast": ("#34D399", "#059669"), "brightness_toast": ("#FBBF24", "#D97706"),
         "hoversage_drop": ("#10E88A", "#059669"), "quota_alerts": ("#FB7185", "#E11D48"),
         "agents": ("#C084FC", "#5B3FD6"), "codex": ("#4B5263", "#262A36"), "antigravity": ("#5ED39B", "#22A06B")}


# ---------- значки (белые рисунки на плитке и в капсуле) ----------

def g_phone(p, r, color):
    """Трубка."""
    p.setPen(QPen(color, r.width() * 0.16, Qt.SolidLine, Qt.RoundCap))
    path = QPainterPath()
    path.moveTo(r.left() + r.width() * 0.22, r.top() + r.height() * 0.62)
    path.quadTo(r.center().x(), r.top() + r.height() * 0.28, r.right() - r.width() * 0.22, r.top() + r.height() * 0.62)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def g_bell(p, r, color):
    """Колокольчик."""
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    w, h, x, y = r.width(), r.height(), r.left(), r.top()
    path = QPainterPath()
    path.moveTo(x + w * 0.22, y + h * 0.68)
    path.quadTo(x + w * 0.3, y + h * 0.58, x + w * 0.3, y + h * 0.45)
    path.cubicTo(x + w * 0.3, y + h * 0.18, x + w * 0.7, y + h * 0.18, x + w * 0.7, y + h * 0.45)
    path.quadTo(x + w * 0.7, y + h * 0.58, x + w * 0.78, y + h * 0.68)
    path.closeSubpath()
    p.drawPath(path)
    p.drawEllipse(QPointF(x + w * 0.5, y + h * 0.76), w * 0.08, w * 0.08)


def g_mic(p, r, color):
    """Микрофон."""
    w, h, x, y = r.width(), r.height(), r.left(), r.top()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(x + w * 0.38, y + h * 0.18, w * 0.24, h * 0.42), w * 0.12, w * 0.12)
    p.setPen(QPen(color, w * 0.07, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(x + w * 0.27, y + h * 0.3, w * 0.46, h * 0.42), 180 * 16, 180 * 16)
    p.drawLine(QPointF(x + w * 0.5, y + h * 0.72), QPointF(x + w * 0.5, y + h * 0.84))


def g_keys(p, r, color):
    """Клавиатура (раскладка)."""
    w, h, x, y = r.width(), r.height(), r.left(), r.top()
    p.setPen(QPen(color, w * 0.07))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(x + w * 0.16, y + h * 0.3, w * 0.68, h * 0.42), w * 0.08, w * 0.08)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    for i in range(4):
        p.drawRect(QRectF(x + w * (0.25 + i * 0.14), y + h * 0.4, w * 0.07, h * 0.07))
    p.drawRect(QRectF(x + w * 0.32, y + h * 0.56, w * 0.36, h * 0.07))


def g_spark(p, r, color):
    """Звёздочка помощника."""
    c, s = r.center(), r.width() * 0.34
    path = QPainterPath()
    path.moveTo(c.x(), c.y() - s)
    path.quadTo(c.x(), c.y(), c.x() + s, c.y())
    path.quadTo(c.x(), c.y(), c.x(), c.y() + s)
    path.quadTo(c.x(), c.y(), c.x() - s, c.y())
    path.quadTo(c.x(), c.y(), c.x(), c.y() - s)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(path)


def g_target(p, r, color):
    """Target emblem for Hoversage AI quota items."""
    c = r.center()
    rad = r.width() * 0.28
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(color, r.width() * 0.085))
    p.drawEllipse(c, rad, rad)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawEllipse(c, rad * 0.38, rad * 0.38)


def g_battery(p, r, color):
    """Battery emblem for power toast tile."""
    x, y, w, h = r.left(), r.top(), r.width(), r.height()
    body = QRectF(x + w * 0.16, y + h * 0.30, w * 0.60, h * 0.40)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(color, w * 0.07))
    p.drawRoundedRect(body, w * 0.08, w * 0.08)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(body.right() + w * 0.04, y + h * 0.41, w * 0.08, h * 0.18), w * 0.03, w * 0.03)
    p.drawRoundedRect(body.adjusted(w * 0.08, h * 0.09, -w * 0.18, -h * 0.09), w * 0.03, w * 0.03)


def g_sun(p, r, color):
    """Sun emblem for brightness HUD tile."""
    import math
    c = r.center()
    rad = r.width() * 0.17
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawEllipse(c, rad, rad)
    p.setPen(QPen(color, r.width() * 0.075, Qt.SolidLine, Qt.RoundCap))
    for i in range(8):
        a = i * math.pi / 4
        p.drawLine(QPointF(c.x() + math.cos(a) * rad * 1.48, c.y() + math.sin(a) * rad * 1.48),
                   QPointF(c.x() + math.cos(a) * rad * 1.98, c.y() + math.sin(a) * rad * 1.98))


GLYPHS = {"calls": g_phone, "notifications": g_bell, "privacy": g_mic, "layout_toast": g_keys,
          "battery_toast": g_battery, "brightness_toast": g_sun, "hoversage_drop": g_target,
          "quota_alerts": g_target, "agents": g_spark, "codex": g_spark, "antigravity": g_spark}


def tile(key):
    """Рисовалка значка строки: плитка с градиентом и белым рисунком (как app_icon у виджетов)."""
    if key == "weather_idle":
        return icons.app_icon("weather", 22)
    if key == "claude":
        return icons.app_icon("claude", 22)
    top, bot = TILES.get(key, ("#9aa3b5", "#6b7489"))
    glyph = GLYPHS.get(key, g_spark)

    def draw(p, r):
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(top))
        g.setColorAt(1, QColor(bot))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, r.width() * 0.26, r.width() * 0.26)
        glyph(p, r, QColor(255, 255, 255))
    return draw


def pretty_keys(text):
    """«ctrl+alt+i» -> «Ctrl + Alt + I»."""
    parts = [k.upper() if len(k) == 1 or k[:1] == "f" and k[1:].isdigit() else k.capitalize()
             for k in (text or "ctrl+alt+i").split("+")]
    return " + ".join(parts)


# ---------- строка списка с переключателем ----------

class ItemRow(QWidget):
    """Строка «что показывать»: ListRow (выбор) и справа его переключатель. Выделение — на всю строку."""

    def __init__(self, title, sub, icon, control, on_pick):
        super().__init__()
        self.row = ListRow(title, sub, icon)
        self.row.clicked.connect(on_pick)
        self.selected = False
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 8, 0)
        h.setSpacing(4)
        h.addWidget(self.row, 1)
        h.addWidget(control, 0, Qt.AlignVCenter)

    def set_selected(self, on):
        if on != self.selected:
            self.selected = on
            self.update()

    def paintEvent(self, event):
        if not self.selected:
            return
        dark = bool(getattr(self.window(), "dark", True))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(skins.ACCENT)
        c.setAlpha(70 if dark else 55)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        p.end()


# ---------- сцена ----------

def _previews():
    """Картинки содержимого острова (tools/render_island_previews.py — настоящим кодом острова) и их размеры."""
    global _PREVIEW_SIZES
    if _PREVIEW_SIZES is None:
        try:
            with open(os.path.join(PREVIEWS, "sizes.json"), encoding="utf-8") as f:
                _PREVIEW_SIZES = json.load(f)
        except (OSError, ValueError):
            _PREVIEW_SIZES = {}
    return _PREVIEW_SIZES


PREVIEWS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "island_previews")
_PREVIEW_SIZES = None
_PIX = {}


def preview_pix(key, dark, kind):
    """Содержимое капсулы: картинка на языке программы (нет такой — русская)."""
    for code in (LANG, "ru"):
        name = f"{key}_{code}_{'dark' if dark else 'light'}_{kind}.png"
        if name not in _PIX:
            path = os.path.join(PREVIEWS, name)
            _PIX[name] = QPixmap(path) if os.path.exists(path) else None
        if _PIX[name] is not None:
            return _PIX[name]
    return None


class IslandScene(Stage):
    """Верх экрана: капсула острова с выбранным событием — свёрнутая и раскрытая, как они на самом деле выглядят.
    Содержимое — картинки, нарисованные кодом самого острова; стекло капсулы — здесь, в цвете текущей темы."""

    def __init__(self):
        super().__init__(min_h=290)
        self.key = "calls"
        self.agent_title = ""
        self.island_dark = None   # тема стекла острова; None — как у каталога
        self.shown = True         # «Показывать остров»
        self.item_on = True       # выбранный пункт включён
        self.f_small = QFont("Segoe UI")
        self.f_small.setPixelSize(12)

    def set(self, **kw):
        changed = False
        for name, val in kw.items():
            if getattr(self, name) != val:
                setattr(self, name, val)
                changed = True
        if changed:
            self.update()

    def capsule(self, p, r, dark):
        """Стекло капсулы, как у острова: заливка, оттенок темы оформления, объём и кромка."""
        radius = min(r.height() / 2, 30)
        path = QPainterPath()
        path.addRoundedRect(r, radius, radius)
        p.fillPath(path, QColor(10, 10, 14, 215) if dark else QColor(242, 242, 246, 225))
        tint = skins.tint_brush(r)
        if tint is not None:
            brush, k = tint
            p.save()
            p.setOpacity(min(1.0, k))
            p.fillPath(path, brush)
            p.restore()
        skins.bevel(p, path, r, dark, 0.6, cache=False)
        pen, width = skins.rim_pen(r, dark)
        p.setPen(QPen(pen, width))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def paint_content(self, p, rect, dark):
        isl = dark if self.island_dark is None else self.island_dark
        # кромка экрана сверху (внутри скруглённой сцены)
        edge = QPainterPath()
        edge.addRoundedRect(rect, self.RADIUS, self.RADIUS)
        p.save()
        p.setClipPath(edge)
        p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 6), QColor(0, 0, 0, 60) if dark else QColor(255, 255, 255, 120))
        p.restore()
        if self.key in ("hoversage_drop", "quota_alerts", "battery_toast", "brightness_toast"):
            self._paint_hoversage_preview(p, rect, dark, isl)
            return
        sizes = _previews().get(self.key, {})
        kinds = [k for k in ("small", "big") if k in sizes]
        if not kinds:
            return
        gap = 48.0
        total = sum(sizes[k][0] for k in kinds) + gap * (len(kinds) - 1)
        tall = max(sizes[k][1] for k in kinds)
        s = min(1.3, (rect.width() - 48) / total)
        x0 = rect.center().x() - total * s / 2
        y0 = rect.top() + (rect.height() - tall * s) / 2 - 12
        cap = QColor(255, 255, 255, 200) if dark else QColor(30, 30, 40, 190)
        labels = {"small": tr("Свёрнутый"), "big": tr("Развёрнутый")} if len(kinds) == 2 else             {kinds[0]: tr("Так выглядит на острове")}
        x = x0
        for kind in kinds:
            w, h = sizes[kind]
            r = QRectF(x, y0 + (tall - h) * s / 2, w * s, h * s)
            p.save()
            p.setOpacity(1.0 if self.shown else 0.4)
            self.capsule(p, r, isl)
            pix = preview_pix(self.key, isl, kind)
            if pix is not None:
                p.setOpacity(p.opacity() * (1.0 if self.item_on else 0.45))
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(r, pix, QRectF(pix.rect()))
            p.restore()
            p.setFont(self.f_small)
            p.setPen(cap)
            p.drawText(QRectF(r.left() - 20, r.bottom() + 12, r.width() + 40, 18), Qt.AlignCenter, labels[kind])
            x += w * s + gap

    def _paint_hoversage_preview(self, p, rect, dark, isl):
        fg = QColor("#f4f4f7") if isl else QColor("#151517")
        dim = QColor(244, 244, 247, 145) if isl else QColor(21, 21, 23, 140)
        cap = QColor(255, 255, 255, 200) if dark else QColor(30, 30, 40, 190)
        opacity = (1.0 if self.shown else 0.4) * (1.0 if self.item_on else 0.45)
        p.save()
        p.setOpacity(opacity)
        if self.key == "brightness_toast":
            r = QRectF(rect.center().x() - 135, rect.center().y() - 22, 270, 38)
            self.capsule(p, r, isl)
            acc = QColor("#fbbf24")
            g_sun(p, QRectF(r.left() + 10, r.center().y() - 12, 24, 24), acc)
            bar = QRectF(r.left() + 44, r.center().y() - 3, r.width() - 100, 6)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 42) if isl else QColor(0, 0, 0, 30))
            p.drawRoundedRect(bar, 3, 3)
            g = QLinearGradient(bar.topLeft(), bar.topRight())
            g.setColorAt(0, acc)
            g.setColorAt(1, QColor("#fef3c7") if isl else QColor("#d97706"))
            p.setBrush(g)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * 0.78, bar.height()), 3, 3)
            f2 = QFont("Bahnschrift SemiBold")
            f2.setPixelSize(14)
            p.setFont(f2)
            p.setPen(fg)
            p.drawText(QRectF(r.right() - 52, r.top(), 38, r.height()), Qt.AlignRight | Qt.AlignVCenter, "78%")
            p.restore()
            p.setFont(self.f_small)
            p.setPen(cap)
            p.drawText(QRectF(r.left(), r.bottom() + 14, r.width(), 18), Qt.AlignCenter, tr("Так выглядит на острове"))
            return
        if self.key == "battery_toast":
            r = QRectF(rect.center().x() - 144, rect.center().y() - 22, 288, 38)
            self.capsule(p, r, isl)
            acc = QColor("#30d158")
            body = QRectF(r.left() + 14, r.center().y() - 7.5, 24, 15)
            p.setPen(QPen(fg, 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(body, 4, 4)
            p.setPen(Qt.NoPen)
            p.setBrush(fg)
            p.drawRoundedRect(QRectF(body.right() + 1.2, r.center().y() - 3, 2.4, 6), 1.1, 1.1)
            p.setBrush(acc)
            p.drawRoundedRect(body.adjusted(2.5, 2.5, -5.5, -2.5), 2, 2)
            f = QFont("Segoe UI Semibold")
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(fg)
            p.drawText(QRectF(r.left() + 50, r.top(), 170, r.height()), Qt.AlignLeft | Qt.AlignVCenter, tr("Зарядка"))
            f2 = QFont("Bahnschrift SemiBold")
            f2.setPixelSize(14)
            p.setFont(f2)
            p.setPen(acc.lighter(115) if isl else acc.darker(155))
            p.drawText(QRectF(r.right() - 58, r.top(), 44, r.height()), Qt.AlignRight | Qt.AlignVCenter, "84%")
            p.restore()
            p.setFont(self.f_small)
            p.setPen(cap)
            p.drawText(QRectF(r.left(), r.bottom() + 14, r.width(), 18), Qt.AlignCenter, tr("Так выглядит на острове"))
            return
        if self.key == "quota_alerts":
            r = QRectF(rect.center().x() - 180, rect.center().y() - 24, 360, 40)
            self.capsule(p, r, isl)
            accent = QColor("#ff453a")
            g_target(p, QRectF(r.left() + 10, r.center().y() - 12, 24, 24), accent)
            f = QFont("Segoe UI Semibold")
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(fg)
            p.drawText(QRectF(r.left() + 38, r.top(), 196, r.height()), Qt.AlignLeft | Qt.AlignVCenter, "Claude Code · 5h Session")
            pill = QRectF(r.right() - 118, r.center().y() - 10, 106, 20)
            p.setPen(QPen(QColor(255, 69, 58, 130), 1))
            p.setBrush(QColor(255, 69, 58, 52))
            p.drawRoundedRect(pill, 10, 10)
            f2 = QFont("Bahnschrift SemiBold")
            f2.setPixelSize(11)
            p.setFont(f2)
            p.setPen(QColor("#ff8a80") if isl else QColor("#b91c1c"))
            p.drawText(pill, Qt.AlignCenter, "5% left · 1h 12m")
            p.restore()
            p.setFont(self.f_small)
            p.setPen(cap)
            p.drawText(QRectF(r.left(), r.bottom() + 14, r.width(), 18), Qt.AlignCenter, tr("Так выглядит на острове"))
            return
        # Hoversage drop + expanded card preview
        r_sm = QRectF(rect.center().x() - 250, rect.center().y() - 20, 116, 36)
        r_dr = QRectF(r_sm.right() + 8, r_sm.top(), 36, 36)
        r_big = QRectF(r_dr.right() + 34, rect.center().y() - 68, 290, 132)
        for box in (r_sm, r_dr, r_big):
            self.capsule(p, box, isl)
        f_clk = QFont("Bahnschrift SemiBold")
        f_clk.setPixelSize(15)
        p.setFont(f_clk)
        p.setPen(fg)
        p.drawText(r_sm, Qt.AlignCenter, "21:30")
        acc = QColor("#10e88a")
        dc = r_dr.center()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(16, 232, 138, 65), 2.5))
        p.drawEllipse(dc, 10.5, 10.5)
        p.setPen(QPen(acc, 2.5, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(dc.x() - 10.5, dc.y() - 10.5, 21, 21), 90 * 16, -275 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(acc)
        p.drawEllipse(dc, 2.6, 2.6)
        # Expanded card header + 3 mini bars
        g_target(p, QRectF(r_big.left() + 12, r_big.top() + 10, 22, 22), QColor("#ef4444"))
        fh = QFont("Segoe UI Semibold")
        fh.setPixelSize(13)
        p.setFont(fh)
        p.setPen(fg)
        p.drawText(QRectF(r_big.left() + 38, r_big.top() + 10, 120, 22), Qt.AlignLeft | Qt.AlignVCenter, "Hoversage · 14 live")
        p.setPen(dim)
        p.setFont(self.f_small)
        p.drawText(QRectF(r_big.right() - 92, r_big.top() + 10, 78, 22), Qt.AlignRight | Qt.AlignVCenter, "42.8M tok")
        for i, (nm, frac, col) in enumerate((("Claude Code", 0.72, acc), ("Codex", 0.44, acc), ("Antigravity", 0.18, QColor("#ff9f0a")))):
            y = r_big.top() + 42 + i * 28
            p.setPen(fg)
            p.drawText(QRectF(r_big.left() + 16, y, 160, 14), Qt.AlignLeft | Qt.AlignVCenter, nm)
            p.setPen(dim)
            p.drawText(QRectF(r_big.right() - 80, y, 64, 14), Qt.AlignRight | Qt.AlignVCenter, f"{int(frac * 100)}% left")
            bar = QRectF(r_big.left() + 16, y + 17, r_big.width() - 32, 4.5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 34) if isl else QColor(0, 0, 0, 28))
            p.drawRoundedRect(bar, 2.25, 2.25)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * frac, bar.height()), 2.25, 2.25)
        p.restore()
        p.setFont(self.f_small)
        p.setPen(cap)
        p.drawText(QRectF(r_sm.left(), r_big.bottom() + 12, r_dr.right() - r_sm.left(), 18), Qt.AlignCenter, tr("Свёрнутый"))
        p.drawText(QRectF(r_big.left(), r_big.bottom() + 12, r_big.width(), 18), Qt.AlignCenter, tr("Развёрнутый"))


# ---------- раздел ----------

class IslandPane(IslandPage):
    """Раздел «Остров» в три колонки. Конструктор — как у IslandPage (main.py передаёт Switch, Segmented)."""

    def __init__(self, Switch, Segmented):
        super().__init__(Switch, Segmented)
        if not self.folder:  # острова нет — остаётся старая надпись
            return
        self.sel = None
        self.items = {}       # ключ -> (ItemRow, переключатель, название, описание)
        self._state = None
        pane = ThreePane()
        self.build_list(pane)
        self.build_center(pane)
        self.build_options(pane)
        # подписи помощников больше не на экране, но старый load_agents пишет в них — пусть живут скрытыми
        for _, note in self.agent_rows.values():
            note.setParent(self)
            note.hide()
        QWidget().setLayout(self.layout())  # старая раскладка (контролы уже переложены) уходит вместе с карточками
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(pane)
        self.pick("calls")

    # ---- слева: что показывать
    def build_list(self, pane):
        lay = pane.list_lay
        lay.addWidget(group_label(tr("Что показывать на острове")))
        lay.addWidget(group_label(tr("События")))
        for key, title, sub in (
                ("weather_idle", tr("Погода"), tr("Пилюля слева от острова")),
                ("calls", tr("Звонки"), "Discord, Telegram, Zoom"),
                ("notifications", tr("Уведомления"), tr("От кого и первая строка")),
                ("privacy", tr("Микрофон"), tr("Точка, пока он пишет")),
                ("layout_toast", tr("Раскладка"), tr("Когда меняешь язык ввода")),
                ("battery_toast", tr("Батарея"), tr("Зарядка и низкий заряд")),
                ("brightness_toast", tr("Яркость"), tr("Шкала яркости ноутбука")),
                ("hoversage_drop", tr("AI-лимиты"), tr("Капля Hoversage справа")),
                ("quota_alerts", tr("Сигналы лимитов"), tr("Когда AI близок к лимиту"))):
            sw = self.shows[key]
            self.add_item(lay, key, title, sub, sw, sw.toolTip())
        lay.addWidget(group_label(tr("AI-помощники")))
        about = tr("Остров показывает, чем занят помощник: думает, правит файл, ждёт твоего ответа. Хук передаёт "
                   "только это — без текста разговора и содержимого файлов.")
        sw = self.shows["agents"]
        self.add_item(lay, "agents", tr("Все помощники"), tr("Показывать на острове"), sw, sw.toolTip() + "\n" + about)
        for agent, (s, _) in self.agent_rows.items():
            self.add_item(lay, agent, self.ac.AGENTS[agent]["title"], " ", s, about + "\n" + s.toolTip())
        lay.addStretch()

    def add_item(self, lay, key, title, sub, control, desc):
        item = ItemRow(title, sub, tile(key), control, lambda k=key: self.pick(k))
        item.setToolTip(control.toolTip())
        control.toggled.connect(lambda _on: self.refresh())
        lay.addWidget(item)
        self.items[key] = (item, control, title, desc)

    # ---- центр: главный переключатель, сцена, подпись
    def build_center(self, pane):
        top = GlassFrame(objectName="tile")  # внутри центральной панели
        h = QHBoxLayout(top)
        h.setContentsMargins(18, 12, 16, 12)
        h.setSpacing(12)
        title = QLabel(tr("Показывать остров"))
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        title.setToolTip(self.enabled.toolTip())
        h.addWidget(title)
        self.keys_label = QLabel("", objectName="dim")
        self.keys_label.setToolTip(self.hotkey.toolTip())
        h.addWidget(self.keys_label)
        h.addStretch()
        h.addWidget(self.enabled, 0, Qt.AlignVCenter)
        self.enabled.toggled.connect(lambda _on: self.refresh())
        pane.center.addWidget(top)
        self.scene = IslandScene()
        pane.center.addWidget(self.scene, 1)
        self.head = Head()
        pane.center.addWidget(self.head)
        # язык — пять вариантов в ряд, в колонку справа не влезает
        card = GlassFrame(objectName="tile")
        h = QHBoxLayout(card)
        h.setContentsMargins(18, 10, 16, 10)
        h.setSpacing(12)
        label = QLabel(tr("Язык"))
        label.setToolTip(self.lang.toolTip())
        h.addWidget(label)
        h.addStretch()
        h.addWidget(self.lang, 0, Qt.AlignVCenter)
        pane.center.addWidget(card)

    # ---- справа: настройки
    def build_options(self, pane):
        lay = pane.opts_lay
        card, v = options_card(tr("Программа"), tr("Всё применяется сразу — остров подхватывает изменения сам."))
        v.addWidget(option_row(tr("Динамический остров"), self.program, tip=self.program.toolTip()))
        v.addWidget(self.program_note)
        lay.addWidget(card)

        card, v = options_card(tr("Вид"))
        v.addWidget(option_row(tr("Всегда показывать"), self.shows["always"], tip=self.shows["always"].toolTip()))
        v.addWidget(option_row(tr("Линия"), self.line, tip=self.line.toolTip()))
        v.addWidget(option_row(tr("Видно в стримах"), self.streams, tip=self.streams.toolTip()))
        v.addWidget(self.stack_row(tr("Монитор"), self.monitor))
        lay.addWidget(card)

        card, v = options_card(tr("Стекло"))
        v.addWidget(option_row(tr("Как у виджетов"), self.follow, tip=self.follow.toolTip()))
        v.addWidget(option_row(tr("Акрил"), self.acrylic, tip=self.acrylic.toolTip()))
        for key, text in (("blur", tr("Размытие")), ("haze", tr("Замутнение")), ("fill", tr("Заливка"))):
            slider, value, _ = self.sliders[key]
            v.addWidget(self.slider_row(text, slider, value))
        v.addWidget(self.stack_row(tr("Тема"), self.theme))
        lay.addWidget(card)

        card, v = options_card(tr("Размер текста"))
        v.addWidget(self.slider_row(None, self.font, self.font_value))
        lay.addWidget(card)

        card, v = options_card(tr("Горячая клавиша"))
        self.hotkey.setFixedWidth(150)
        v.addWidget(option_row(tr("Спрятать / вернуть"), self.hotkey, tip=self.hotkey.toolTip()))
        hint = QLabel(tr("Сочетание не срабатывает — значит, оно занято другой программой: выбери другое."),
                      objectName="dim", wordWrap=True)
        hint.setStyleSheet("font-size: 12px;")
        v.addWidget(hint)
        lay.addWidget(card)
        lay.addStretch()

    @staticmethod
    def slider_row(text, slider, value):
        """Ползунок во всю ширину карточки: сверху название и значение."""
        row = QWidget()
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        if text:
            label = QLabel(text)
            label.setToolTip(slider.toolTip())
            h.addWidget(label)
        h.addStretch()
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h.addWidget(value)
        v.addLayout(h)
        slider.setMinimumWidth(0)
        slider.setMaximumWidth(QMAX)
        v.addWidget(slider)
        return row

    @staticmethod
    def stack_row(text, control):
        """Название сверху, контрол под ним (широкий сегмент)."""
        row = QWidget()
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        label = QLabel(text)
        label.setToolTip(control.toolTip())
        v.addWidget(label)
        v.addWidget(control, 0, Qt.AlignLeft)
        return row

    # ---- выбор и состояние
    def pick(self, key):
        self.sel = key
        for k, (item, *_rest) in self.items.items():
            item.set_selected(k == key)
        self._state = None
        self.refresh()

    def agent_state(self, agent):
        """Состояние помощника коротко: подключён / не установлен / установлен / ошибка."""
        if agent in self.agent_err:
            return self.agent_err[agent]
        if not self.ac.installed(agent):
            return tr("не установлен")
        return tr("подключён") if self.ac.connected(agent) else tr("установлен")

    def refresh(self):
        """Подписи помощников, подпись под сценой и сама сцена — по свежим данным."""
        if not self.sel:
            return
        self.program_note.setVisible(bool(self.program_note.text()))
        agents = {a: self.agent_state(a) for a in self.agent_rows}
        data = self.cfg.read()
        theme = self.look(data)["theme"]
        state = (self.sel, self.enabled.isChecked(), tuple(c.isChecked() for _i, c, _t, _d in self.items.values()),
                 tuple(agents.items()), theme, data.get("hotkey"))
        if state == self._state:
            return
        self._state = state
        for agent, text in agents.items():
            row = self.items[agent][0].row
            if row.sub != text:
                row.sub = text
                row.update()
        self.keys_label.setText(pretty_keys((data.get("hotkey") or "ctrl+alt+i").lower()))
        item, control, title, desc = self.items[self.sel]
        if self.sel in agents:
            chip = agents[self.sel]
        else:
            chip = tr("Показывается") if control.isChecked() else tr("Выключено")
        self.head.set(title, chip, desc.replace("\n", " "))
        self.scene.set(key=self.sel if self.sel != "agents" else "claude",
                       agent_title=self.ac.AGENTS.get(self.sel if self.sel in agents else "claude")["title"],
                       island_dark=None if theme == "auto" else theme == "dark",
                       shown=self.enabled.isChecked(), item_on=control.isChecked())

    def load(self):
        super().load()
        if self.folder and getattr(self, "sel", None):
            self.refresh()
