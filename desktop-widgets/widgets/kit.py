"""Общее рисование новых виджетов — те же размеры и приёмы, что у старых («Вода», «Таймер», «Луна»):
цвета текста, шрифты, плашка-чип, кольцо в плитке слева, круглые стеклянные кнопки со значками, полоска."""
from functools import lru_cache
import skins
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QFont, QFontMetricsF, QPen

ACCENT = skins.ACCENT   # цвет темы оформления (общий объект — перекрашивается при смене темы)
CYAN = skins.ACCENT2
GREEN, AMBER, RED, GRAY = QColor("#4ade80"), QColor("#ffb547"), QColor("#ff5a5f"), QColor("#9aa0aa")


def ring_tile(r):
    """Кольцо в квадратной плитке слева, как у «Воды» и «Видеокарты»: (центр, радиус, плитка)."""
    tile = QRectF(r.left() + 14, r.top() + 14, r.height() - 28, r.height() - 28)
    return tile.center(), tile.width() / 2 - 10, tile


def ring_label(p, c, R, big, small, fg, dim):
    """Подпись в кольце, как у «Воды»: крупно Bahnschrift и мелкая серая подпись под ним."""
    text(p, QRectF(c.x() - R, c.y() - R * 0.36, 2 * R, R * 0.55), big, fg, int(R * 0.5), "Bahnschrift SemiBold", Qt.AlignCenter)
    text(p, QRectF(c.x() - R, c.y() + R * 0.22, 2 * R, 16), small, dim, 11, align=Qt.AlignCenter)


def ink(widget):
    """(текст, второстепенный текст, дорожка полосок) под тему виджета."""
    fg = QColor("#ededf0") if widget.dark else QColor("#151517")
    dim, track = QColor(fg), QColor(fg)
    dim.setAlpha(140)
    track.setAlpha(30)
    return fg, dim, track


@lru_cache(maxsize=64)
def font(size, family="Segoe UI"):
    f = QFont(family)
    f.setPixelSize(size)
    return f


@lru_cache(maxsize=64)
def _fm(size, family="Segoe UI"):
    return QFontMetricsF(font(size, family))


def text(p, rect, value, color, size=12, family="Segoe UI", align=Qt.AlignLeft | Qt.AlignVCenter, elide=False):
    f = font(size, family)
    p.setFont(f)
    p.setPen(color)
    if elide:
        value = _fm(size, family).elidedText(value, Qt.ElideRight, rect.width())
    p.drawText(rect, align, value)


def chip(p, r, label, color, dark):
    """Плашка состояния в правом верхнем углу карточки r. Возвращает её ширину (заголовку — оставшееся)."""
    f = font(11, "Segoe UI Semibold")
    w = _fm(11, "Segoe UI Semibold").horizontalAdvance(label) + 24
    pill = QRectF(r.right() - 16 - w, r.top() + 15, w, 20)
    bg = QColor(color)
    bg.setAlpha(48 if dark else 58)
    edge = QColor(color)
    edge.setAlpha(95 if dark else 110)
    p.setPen(QPen(edge, 1.0))
    p.setBrush(bg)
    p.drawRoundedRect(pill.adjusted(0.5, 0.5, -0.5, -0.5), 9.5, 9.5)
    dc = QPointF(pill.left() + 11.5, pill.center().y())
    halo = QColor(color)
    halo.setAlpha(72 if dark else 58)
    p.setPen(Qt.NoPen)
    p.setBrush(halo)
    p.drawEllipse(dc, 5.5, 5.5)
    p.setBrush(color)
    p.drawEllipse(dc, 3.2, 3.2)
    p.setFont(f)
    p.setPen(QColor(color).lighter(138) if dark else QColor(color).darker(195))
    p.drawText(pill.adjusted(19, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, label)
    return w


def button(p, rect, label, fg, dark, color=None, size=12, tint=None, hover=False):
    """Кнопка-таблетка с обводкой, как у «Таймера»: с цветом — главная; tint — стеклянная с цветной подписью."""
    p.setPen(QPen(QColor(255, 255, 255, (115 if hover else 70) if dark else (220 if hover else 170)), 1))
    if color is not None:
        p.setBrush(QColor(color).lighter(110) if hover else color)
    elif tint is not None:
        bg = QColor(tint)
        bg.setAlpha((82 if hover else 55) if dark else (98 if hover else 70))  # как плашка-чип
        p.setBrush(bg)
    else:
        p.setBrush(QColor(255, 255, 255, (52 if hover else 30) if dark else (180 if hover else 140)))
    rad = min(rect.height(), rect.width()) / 2
    p.drawRoundedRect(rect, rad, rad)
    if color is None:  # стеклянная — с объёмной кромкой, как карточка (цветная — сплошная, как в шторке)
        import skins
        from PySide6.QtGui import QPainterPath
        pill = QPainterPath()
        pill.addRoundedRect(QRectF(rect), rad, rad)
        skins.bevel(p, pill, QRectF(rect), dark, 0.4)
    if color is not None:
        c_btn = QColor(color)
        lum = 0.299 * c_btn.red() + 0.587 * c_btn.green() + 0.114 * c_btn.blue()
        ink = QColor("#0b0f14") if lum > 152 else QColor("white")
    elif tint is not None:
        ink = QColor(tint).lighter(130) if dark else QColor(tint).darker(170)
    else:
        ink = fg
    text(p, rect, label, ink, size, "Segoe UI Semibold", Qt.AlignCenter)


def sweep(center, color, color2):
    """Перелив по кругу для дуги, которая идёт от 12 часов по часовой: в начале color2, к концу — color.
    Шов перелива отодвинут за начало дуги на 12°: скруглённый кончик дуги заходит чуть левее 12 часов,
    и при шве ровно на 12 часах он красился цветом с другого конца (у таймера — зелёный/голубой кусочек,
    у помидора — рыжий)."""
    grad = QConicalGradient(center, 102)
    grad.setColorAt(0, color)
    grad.setColorAt(0.955, color2)
    grad.setColorAt(1, color2)
    return grad


def ring_brush(center, color, color2, frac):
    """Чем красить дугу: перелив, а полное кольцо — ровным цветом. У полного кольца перелив сходится сам с собой,
    и на стыке у 12 часов был виден резкий шов (таймер на паузе с полным кольцом)."""
    if frac >= 0.995:
        return QColor((color.red() + color2.red()) // 2, (color.green() + color2.green()) // 2,
                      (color.blue() + color2.blue()) // 2)
    return sweep(center, color, color2)


def ring(p, center, radius, frac, color, track, width=12, color2=None):
    """Кольцо прогресса с мягким свечением дуги; color2 — второй цвет (перелив по кругу)."""
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(track, width, Qt.SolidLine, Qt.RoundCap))
    p.drawEllipse(center, radius, radius)
    if frac > 0:
        box = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
        span = int(-min(1.0, frac) * 360 * 16)
        glow_c = QColor(color2 or color)
        glow_c.setAlpha(44)
        p.setPen(QPen(glow_c, width + 6, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(box, 90 * 16, span)
        brush = ring_brush(center, color, color2, frac) if color2 is not None else color
        p.setPen(QPen(brush, width, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(box, 90 * 16, span)


def bead(p, rect, dark, color=None, hover=False):
    """Круглая кнопка, как в шторке ColorOS 17: ровный светлый полупрозрачный круг (с цветом — сплошной),
    тонкая кромка светится по диагонали — ярче слева сверху и справа снизу."""
    from PySide6.QtGui import QLinearGradient
    rect = QRectF(rect)
    p.save()
    p.setPen(Qt.NoPen)
    if color is not None:
        bg = QColor(color).lighter(112) if hover else QColor(color)
        if hover:
            halo = QColor(color)
            halo.setAlpha(64)
            p.setBrush(halo)
            p.drawEllipse(rect.adjusted(-3, -3, 3, 3))
    else:
        bg = QColor(255, 255, 255, (68 if hover else 42) if dark else (195 if hover else 150))
    p.setBrush(bg)
    p.drawEllipse(rect)
    rim = QLinearGradient(rect.topLeft(), rect.bottomRight())
    top = (210 if hover else 150) if dark else 255
    rim.setColorAt(0, QColor(255, 255, 255, top))
    rim.setColorAt(0.5, QColor(255, 255, 255, top // 5 if hover else top // 6))
    rim.setColorAt(1, QColor(255, 255, 255, top // 2))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(rim, 1.2 if hover else 1.1))
    p.drawEllipse(rect.adjusted(0.55, 0.55, -0.55, -0.55))
    p.restore()


def round_button(p, rect, glyph, fg, dark, color=None, hover=False):
    """Круглая стеклянная кнопка со значком, как у «Таймера»; с цветом — главная (контрастный значок)."""
    bead(p, rect, dark, color, hover=hover)
    if color is not None:
        c_btn = QColor(color)
        lum = 0.299 * c_btn.red() + 0.587 * c_btn.green() + 0.114 * c_btn.blue()
        ink = QColor("#0b0f14") if lum > 152 else QColor("white")
    else:
        ink = fg
    draw_glyph(p, glyph, rect.center(), ink)


def draw_glyph(p, name, c, color):
    """Значки кнопок, нарисованные линиями (эмодзи не используем): play, pause, stop, reset, plus, flag, dice."""
    p.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    x, y = c.x(), c.y()
    if name == "plus":
        p.drawLine(QPointF(x - 6, y), QPointF(x + 6, y))
        p.drawLine(QPointF(x, y - 6), QPointF(x, y + 6))
    elif name == "reset":  # круговая стрелка
        p.drawArc(QRectF(x - 6.5, y - 6.5, 13, 13), 60 * 16, 290 * 16)
        p.drawPolyline([QPointF(x + 1, y - 9), QPointF(x + 4.5, y - 5.8), QPointF(x + 0.5, y - 3)])
    elif name == "pause":
        p.setPen(QPen(color, 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x - 3.5, y - 6), QPointF(x - 3.5, y + 6))
        p.drawLine(QPointF(x + 3.5, y - 6), QPointF(x + 3.5, y + 6))
    elif name == "stop":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(x - 5.5, y - 5.5, 11, 11), 2.5, 2.5)
    elif name == "flag":  # круг секундомера — флажок
        p.drawLine(QPointF(x - 4.5, y + 7), QPointF(x - 4.5, y - 7))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon([QPointF(x - 4.5, y - 7), QPointF(x + 6, y - 4), QPointF(x - 4.5, y - 0.5)])
    elif name == "dice":  # бросить — кубик с точками
        p.drawRoundedRect(QRectF(x - 6.5, y - 6.5, 13, 13), 3, 3)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for dx, dy in ((-2.6, -2.6), (2.6, 2.6), (0, 0)):
            p.drawEllipse(QPointF(x + dx, y + dy), 1.3, 1.3)
    else:  # play
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon([QPointF(x - 4, y - 7), QPointF(x + 7, y), QPointF(x - 4, y + 7)])


def bar(p, rect, frac, color, track):
    from PySide6.QtGui import QLinearGradient
    rad = rect.height() / 2
    p.setPen(Qt.NoPen)
    p.setBrush(track)
    p.drawRoundedRect(rect, rad, rad)
    if frac > 0:
        w = max(rect.height(), rect.width() * min(1.0, frac))
        fill = QRectF(rect.left(), rect.top(), w, rect.height())
        base = QColor(color)
        grad = QLinearGradient(fill.topLeft(), fill.topRight())
        grad.setColorAt(0.0, base.darker(108))
        grad.setColorAt(0.72, base)
        grad.setColorAt(1.0, base.lighter(124))
        p.setBrush(grad)
        p.drawRoundedRect(fill, rad, rad)
        if rect.height() >= 5:
            sheen = QRectF(fill.left() + rad * 0.5, fill.top() + 0.6, max(0.0, fill.width() - rad), rect.height() * 0.36)
            if sheen.width() > 2:
                p.setBrush(QColor(255, 255, 255, 58))
                p.drawRoundedRect(sheen, sheen.height() / 2, sheen.height() / 2)
