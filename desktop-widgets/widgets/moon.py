"""Луна: фаза сейчас (рисуем освещённую часть), название фазы, освещённость и сколько дней до полнолуния.
Считается без интернета: от известного новолуния и длины лунного месяца."""
from lang import tr
import math
from datetime import datetime, timezone

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QRadialGradient

from core import DesktopWidget, grid

NEW_MOON = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)  # известное новолуние
SYNODIC = 29.530588853  # лунный месяц, дней
PHASES = [(1.0, tr("Новолуние")), (6.4, tr("Растущий серп")), (8.4, tr("Первая четверть")), (13.8, tr("Растущая луна")),
          (15.8, tr("Полнолуние")), (21.1, tr("Убывающая луна")), (23.1, tr("Последняя четверть")), (28.5, tr("Убывающий серп")),
          (30.0, tr("Новолуние"))]


def moon_age(now=None):
    """Возраст луны в днях от новолуния (0..29.5)."""
    now = now or datetime.now(timezone.utc)
    return ((now - NEW_MOON).total_seconds() / 86400) % SYNODIC


def phase_name(age):
    return next(name for limit, name in PHASES if age < limit)


def moon_image(age, size, dark):
    """Картинка луны size×size: рельеф морей и кратеров, мягкий терминатор, пепельный свет и объём шара."""
    theta = 2 * math.pi * age / SYNODIC  # 0 — новолуние, π — полнолуние
    k = math.cos(theta)
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    x = (x + 0.5) / size * 2 - 1
    y = (y + 0.5) / size * 2 - 1
    d2 = x * x + y * y
    inside = d2 <= 1.0
    z = np.sqrt(np.clip(1.0 - d2, 0.0, 1.0))
    s = np.sqrt(np.clip(1.0 - y * y, 0.0, 1.0))
    # Soft terminator penumbra instead of hard binary cut
    signed = (x - k * s) if theta < math.pi else (-k * s - x)
    lit = np.clip(signed * 7.5 + 0.5, 0.0, 1.0)
    lit = lit * lit * (3.0 - 2.0 * lit)

    # Procedural deterministic lunar maria (Mare Tranquillitatis, Oceanus Procellarum, Tycho)
    maria = np.zeros_like(x)
    for cx, cy, rx, ry, depth in (
        (-0.34, -0.18, 0.36, 0.42, 0.20),
        (0.18, -0.22, 0.30, 0.24, 0.19),
        (0.36, 0.04, 0.24, 0.22, 0.16),
        (-0.08, -0.34, 0.22, 0.18, 0.15),
        (-0.22, 0.22, 0.20, 0.18, 0.12),
        (0.10, 0.38, 0.13, 0.12, 0.09),
    ):
        u = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2
        maria += depth * np.exp(-u * 1.8)
    # Fine multi-frequency crater micro-relief
    tex = (0.045 * np.sin(x * 11.5 + y * 6.2) * np.cos(y * 13.0 - x * 4.5)
           + 0.03 * np.sin(x * 23.0 - y * 19.0)
           + 0.02 * np.cos((x * x + y * y) * 28.0 + x * 9.0))
    albedo = np.clip(1.02 - maria + tex, 0.62, 1.08)

    # Lambertian spherical shading + limb darkening (softer limb on light glass)
    shade = np.clip((0.70 + 0.36 * z) if dark else (0.82 + 0.24 * z), 0.56 if dark else 0.74, 1.06)
    base_lit = np.array([250, 245, 233] if dark else [244, 239, 226], np.float32) * albedo[..., None]
    base_dark = np.array([46, 52, 68] if dark else [164, 172, 188], np.float32) * (0.86 + 0.22 * albedo[..., None])
    # Subtle blue-silver earthshine on dark hemisphere
    rgb = (base_dark * (1.0 - lit[..., None]) + base_lit * lit[..., None]) * shade[..., None]
    alpha = np.clip((1.0 - np.sqrt(d2)) * size / 2.0 + 0.5, 0.0, 1.0) * 255.0
    rgba = np.zeros((size, size, 4), np.uint8)
    rgba[..., :3] = np.clip(rgb, 0, 255)
    rgba[..., 3] = np.where(inside | (alpha > 0), alpha, 0)
    img = QImage(rgba.data, size, size, size * 4, QImage.Format_RGBA8888)
    return img.copy()


class MoonWidget(DesktopWidget):
    key = "moon"
    title = tr("Луна")
    description = tr("Фаза луны и сколько до полнолуния")
    SHAPES = {"tile": (tr("Плитка"), grid(1, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.cache = (None, None)  # (ключ, картинка)
        self.timer = QTimer(self, interval=10 * 60 * 1000, timeout=self.update)  # фаза меняется медленно
        self.timer.start()

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        age = moon_age()
        self.paint_layer(round(age, 2), lambda p, a=age: self._draw_moon(p, a))

    def _draw_moon(self, p, age):
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.card()).adjusted(16, 14, -16, -14)
        dark = bool(self.dark)
        fg = QColor("#ededf0") if dark else QColor("#151517")
        dim = QColor(fg)
        dim.setAlpha(140)
        light = (1 - math.cos(2 * math.pi * age / SYNODIC)) / 2
        size = 70
        key = (round(age, 2), dark)
        if self.cache[0] != key:
            self.cache = (key, moon_image(age, size * 2, dark))
        moon_rect = QRectF(r.right() - size + 2, r.top() + 2, size, size)
        mc = moon_rect.center()
        # Subtle starfield pinpoints in dark mode
        if dark:
            p.setPen(Qt.NoPen)
            for sx, sy, sr, sa in ((0.44, 0.14, 1.1, 110), (0.56, 0.54, 0.9, 85), (0.94, 0.58, 1.2, 120),
                                   (0.76, 0.72, 0.9, 95), (0.48, 0.42, 0.8, 70)):
                p.setBrush(QColor(225, 235, 255, sa))
                p.drawEllipse(QPointF(r.left() + r.width() * sx, r.top() + r.height() * sy), sr, sr)
        # Ethereal moonlight corona scaled by illumination
        halo_r = size * 0.82
        halo = QRadialGradient(mc, halo_r)
        ha = int((34 + 66 * light) if dark else (22 + 34 * light))
        halo.setColorAt(0.0, QColor(246, 240, 220, ha))
        halo.setColorAt(0.55, QColor(210, 224, 255, int(ha * 0.42)))
        halo.setColorAt(1.0, QColor(210, 224, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(mc, halo_r, halo_r)
        p.drawImage(moon_rect, self.cache[1])

        head = QFont("Segoe UI Semibold")
        head.setPixelSize(15)
        p.setFont(head)
        p.setPen(fg)
        p.drawText(QRectF(r.left(), r.top(), r.width(), 20), Qt.AlignLeft | Qt.AlignVCenter, tr("Луна"))
        big = QFont("Bahnschrift SemiBold")
        big.setPixelSize(26)
        p.setFont(big)
        p.drawText(QRectF(r.left(), r.top() + 26, r.width() - size, 32), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{light * 100:.0f}%")
        small = QFont("Segoe UI")
        small.setPixelSize(11)
        p.setFont(small)
        p.setPen(dim)
        p.drawText(QRectF(r.left(), r.top() + 56, r.width(), 14), Qt.AlignLeft | Qt.AlignVCenter, tr("освещена"))
        name = QFont("Segoe UI Semibold")
        name.setPixelSize(13)
        p.setFont(name)
        p.setPen(fg)
        p.drawText(QRectF(r.left(), r.bottom() - 38, r.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, phase_name(age))
        to_full = (SYNODIC / 2 - age) % SYNODIC
        to_new = SYNODIC - age
        p.setFont(small)
        p.setPen(dim)
        text = tr("до полнолуния {:.0f} дн").format(to_full) if age < SYNODIC / 2 else tr("до новолуния {:.0f} дн").format(to_new)
        if to_full < 0.5 or age > SYNODIC - 0.5 or age < 0.5:
            text = tr("сегодня")
        p.drawText(QRectF(r.left(), r.bottom() - 18, r.width(), 16), Qt.AlignLeft | Qt.AlignVCenter, text)
