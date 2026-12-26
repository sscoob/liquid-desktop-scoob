"""Солнце: восход и закат в городе из «Погоды», дуга с солнцем на ней сейчас, длина дня."""
import applog
from lang import tr
import math
import threading
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

import icons
from core import DesktopWidget, RADIUS, config, grid
from widgets.weather import add_location_actions, get_json, resolve_place

ORANGE, GOLD, CORAL = QColor("#ff9f1c"), QColor("#ffd54a"), QColor("#ff6b4a")
TWILIGHT = QColor("#6366f1")


def fetch_sun(place):
    """Восход и закат для места из «Погоды» (точные координаты или автоопределение местоположения)."""
    try:
        resolved = resolve_place(place)
        if not resolved:
            return {"error": tr("город не найден") if (place or {}).get("city") else tr("Укажи город в «Погоде»")}
        name, lat, lon = resolved["city"], resolved["lat"], resolved["lon"]
        data = get_json("https://api.open-meteo.com/v1/forecast", latitude=lat, longitude=lon,
                        daily="sunrise,sunset", timezone="auto", forecast_days=2)
        data["name"] = name
        return data
    except Exception as ex:
        applog.error("sun.fetch_sun", ex)
        return {"error": tr("нет связи ({})").format(type(ex).__name__)}


class SunWidget(DesktopWidget):
    key = "sun"
    title = tr("Солнце")
    description = tr("Восход, закат и длина дня")
    SHAPES = {"arc": (tr("Дуга"), grid(2, 1)), "compact": (tr("Коротко"), grid(1, 1))}
    loaded = Signal(object)

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.data = None
        self.loaded.connect(self.on_data)
        self.timer = QTimer(self, interval=60 * 1000, timeout=self.on_minute)  # солнце сдвигается за минуту
        self.timer.start()
        self.refresh()

    def add_actions(self, menu):
        add_location_actions(menu)
        menu.addAction(tr("Обновить"), self.refresh)

    def refresh(self):
        place = dict(config.section("weather"))
        threading.Thread(target=self._fetch, args=(place,), daemon=True).start()

    def _fetch(self, place):
        data = fetch_sun(place)
        try:
            self.loaded.emit(data)
        except RuntimeError:
            pass

    def on_data(self, data):
        self.data = data
        self.update()

    def on_minute(self):
        if self.data and "error" not in self.data and self.local_now().date().isoformat() != self.data["daily"]["time"][0]:
            self.refresh()  # наступил новый день — новые восход и закат
        self.update()

    def local_now(self):
        offset = timedelta(seconds=self.data.get("utc_offset_seconds", 0))
        return datetime.now(timezone.utc).astimezone(timezone(offset)).replace(tzinfo=None)

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        name = self.data.get("name", "") if self.data else ""
        if not self.data or "error" in self.data:
            key = ("err", self.shape(), name, self.data.get("error") if self.data else None)
        else:
            now = self.local_now()
            key = (self.shape(), name, self.data["daily"]["sunrise"][0], self.data["daily"]["sunset"][0],
                   now.strftime("%Y%m%d%H%M"))
        self.paint_layer(key, self._draw_sun)

    def _draw_sun(self, p):
        r = QRectF(self.card()).adjusted(18, 12, -18, -12)
        dark = bool(self.dark)
        fg = QColor("#ededf0") if dark else QColor("#151517")
        dim = QColor(fg)
        dim.setAlpha(130)
        head = QFont("Segoe UI Semibold")
        head.setPixelSize(15)
        p.setFont(head)
        p.setPen(fg)
        name = self.data.get("name", "") if self.data else ""
        p.drawText(QRectF(r.left(), r.top(), r.width(), 22), Qt.AlignLeft | Qt.AlignVCenter,
                   tr("Солнце · {}").format(name) if name and self.shape() != "compact" else tr("Солнце"))  # 1×1 — без города
        if not self.data or "error" in self.data:
            p.setPen(dim)
            p.drawText(r, Qt.AlignCenter, self.data["error"] if self.data else tr("загрузка…"))
            return

        rise = datetime.fromisoformat(self.data["daily"]["sunrise"][0])
        set_ = datetime.fromisoformat(self.data["daily"]["sunset"][0])
        now = self.local_now()
        frac = (now - rise) / (set_ - rise)
        if self.shape() == "compact":
            self._compact(p, r, rise, set_, fg, dim)
            return

        # дуга: полуэллипс от восхода (слева) до заката (справа) + атмосферное свечение неба
        base = r.bottom() - 34
        arc_h = r.height() - 68
        arc = QRectF(r.left() + 18, base - arc_h, r.width() - 36, 2 * arc_h)
        daytime = 0 < frac < 1

        # Atmospheric sky fill under the solar dome
        dome = QPainterPath()
        dome.moveTo(arc.left(), base)
        dome.arcTo(arc, 180, -180)
        dome.closeSubpath()
        sky = QLinearGradient(0, arc.top(), 0, base)
        if daytime:
            sky.setColorAt(0.0, QColor(255, 196, 82, 56 if dark else 68))
            sky.setColorAt(0.55, QColor(255, 145, 58, 26 if dark else 34))
            sky.setColorAt(1.0, QColor(255, 120, 48, 4))
        else:
            sky.setColorAt(0.0, QColor(99, 102, 241, 48 if dark else 40))
            sky.setColorAt(0.65, QColor(59, 130, 246, 18 if dark else 16))
            sky.setColorAt(1.0, QColor(30, 41, 59, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(sky)
        p.drawPath(dome)

        # Delicate night stars inside dome when sun is below horizon
        if not daytime:
            p.setBrush(QColor(225, 235, 255, 150 if dark else 110))
            for sx, sy, sr in ((0.22, 0.62, 1.3), (0.34, 0.34, 1.0), (0.64, 0.28, 1.4),
                               (0.76, 0.54, 1.1), (0.48, 0.22, 0.9), (0.82, 0.72, 1.0)):
                p.drawEllipse(QPointF(arc.left() + arc.width() * sx, arc.top() + arc_h * sy), sr, sr)

        track = QColor(fg)
        track.setAlpha(55)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(track, 1.8, Qt.DashLine))
        p.drawArc(arc, 0, 180 * 16)

        # Horizon line with warm/cool fade
        hgrad = QLinearGradient(r.left(), base, r.right(), base)
        hc = QColor(GOLD if daytime else TWILIGHT)
        hgrad.setColorAt(0.0, QColor(hc.red(), hc.green(), hc.blue(), 35))
        hgrad.setColorAt(0.5, QColor(hc.red(), hc.green(), hc.blue(), 120 if dark else 95))
        hgrad.setColorAt(1.0, QColor(hc.red(), hc.green(), hc.blue(), 35))
        p.setPen(QPen(hgrad, 1.2))
        p.drawLine(QPointF(r.left(), base), QPointF(r.right(), base))

        if daytime:  # пройденная часть дня — светящаяся золотая дуга и сияющее солнце
            grad = QLinearGradient(arc.left(), 0, arc.right(), 0)
            grad.setColorAt(0.0, CORAL)
            grad.setColorAt(0.45, ORANGE)
            grad.setColorAt(1.0, GOLD)
            glow_pen = QColor(GOLD)
            glow_pen.setAlpha(64)
            p.setPen(QPen(glow_pen, 8.0, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(arc, 180 * 16, int(-frac * 180 * 16))
            p.setPen(QPen(grad, 3.0, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(arc, 180 * 16, int(-frac * 180 * 16))
            a = math.pi * (1 - frac)
            pos = QPointF(arc.center().x() + math.cos(a) * arc.width() / 2,
                          arc.center().y() - math.sin(a) * arc.height() / 2)
            # Subtle vertical light drop to horizon
            beam = QLinearGradient(pos.x(), pos.y(), pos.x(), base)
            beam.setColorAt(0.0, QColor(255, 215, 90, 95))
            beam.setColorAt(1.0, QColor(255, 215, 90, 0))
            p.setPen(QPen(beam, 1.4))
            p.drawLine(pos, QPointF(pos.x(), base))
            # Multi-layer solar corona + bright core
            p.setPen(Qt.NoPen)
            corona = QRadialGradient(pos, 22.0)
            corona.setColorAt(0.0, QColor(255, 240, 170, 210))
            corona.setColorAt(0.35, QColor(255, 195, 65, 115))
            corona.setColorAt(0.7, QColor(255, 150, 40, 36))
            corona.setColorAt(1.0, QColor(255, 150, 40, 0))
            p.setBrush(corona)
            p.drawEllipse(pos, 22.0, 22.0)
            p.setBrush(QColor("#ffd859"))
            p.drawEllipse(pos, 7.2, 7.2)
            p.setBrush(QColor("#fffbeb"))
            p.drawEllipse(pos, 4.2, 4.2)
        else:
            mpos = QPointF(arc.center().x(), base - arc_h * 0.52)
            p.setPen(Qt.NoPen)
            mg = QRadialGradient(mpos, 20.0)
            mg.setColorAt(0.0, QColor(186, 210, 255, 130))
            mg.setColorAt(0.5, QColor(129, 140, 248, 45))
            mg.setColorAt(1.0, QColor(129, 140, 248, 0))
            p.setBrush(mg)
            p.drawEllipse(mpos, 20.0, 20.0)
            p.drawPixmap(mpos - QPointF(12, 12), icons.pixmap("moon", 24))

        # Horizon sunrise / sunset anchor dots
        p.setPen(Qt.NoPen)
        p.setBrush(CORAL if daytime else TWILIGHT)
        p.drawEllipse(QPointF(arc.left(), base), 3.0, 3.0)
        p.setBrush(GOLD if daytime else TWILIGHT)
        p.drawEllipse(QPointF(arc.right(), base), 3.0, 3.0)

        small = QFont("Bahnschrift SemiBold")
        small.setPixelSize(13)
        sub_f = QFont("Segoe UI")
        sub_f.setPixelSize(10)
        for x, align, label, t in ((r.left(), Qt.AlignLeft, tr("восход"), rise), (r.right() - 120, Qt.AlignRight,
                                                                            tr("закат"), set_)):
            p.setFont(small)
            p.setPen(fg)
            p.drawText(QRectF(x, base + 4, 120, 16), align | Qt.AlignVCenter, t.strftime("%H:%M"))
            p.setFont(sub_f)
            p.setPen(dim)
            p.drawText(QRectF(x, base + 19, 120, 14), align | Qt.AlignVCenter, label)

        # Center status: remaining time to sunset/sunrise or daylight length
        length = set_ - rise
        lh, lm = divmod(int(length.total_seconds() // 60), 60)
        if daytime:
            rem_m = max(1, int((set_ - now).total_seconds() // 60))
            rh, rm = divmod(rem_m, 60)
            sub_txt = tr("до заката {} ч {} мин").format(rh, rm) if rh else tr("до заката {} мин").format(rm)
        else:
            next_rise = datetime.fromisoformat(self.data["daily"]["sunrise"][1]) if now >= set_ and len(self.data["daily"]["sunrise"]) > 1 else rise
            rem_m = max(1, int((next_rise - now).total_seconds() // 60))
            rh, rm = divmod(rem_m, 60)
            sub_txt = tr("до восхода {} ч {} мин").format(rh, rm) if rh else tr("до восхода {} мин").format(rm)
        p.setFont(QFont("Segoe UI Semibold", 8))
        p.setPen(GOLD if daytime and dark else ORANGE if daytime else dim)
        p.drawText(QRectF(r.left() + 56, base + 4, r.width() - 112, 16), Qt.AlignHCenter | Qt.AlignVCenter, sub_txt)
        p.setFont(sub_f)
        p.setPen(dim)
        p.drawText(QRectF(r.left() + 56, base + 19, r.width() - 112, 14), Qt.AlignHCenter | Qt.AlignVCenter,
                   tr("день {} ч {} мин").format(lh, lm))

    def _compact(self, p, r, rise, set_, fg, dim):
        """Вид «Коротко» (1×1): восход и закат столбиком — значок, крупное время, подпись; внизу длина дня."""
        h, m = divmod(int((set_ - rise).total_seconds() // 60), 60)
        big = QFont("Bahnschrift SemiBold")
        big.setPixelSize(24)
        label = QFont("Segoe UI")
        label.setPixelSize(11)
        for i, (icon, t, text) in enumerate((("sun", rise, tr("восход")), ("moon", set_, tr("закат")))):
            top = r.top() + 30 + i * 46
            p.drawPixmap(QPointF(r.left(), top + 6), icons.pixmap(icon, 24))
            p.setFont(big)
            p.setPen(fg)
            p.drawText(QRectF(r.left() + 32, top, r.width() - 32, 28), Qt.AlignLeft | Qt.AlignVCenter,
                       t.strftime("%H:%M"))
            p.setFont(label)
            p.setPen(dim)
            p.drawText(QRectF(r.left() + 32, top + 26, r.width() - 32, 14), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.drawText(QRectF(r.left(), r.bottom() - 14, r.width(), 14), Qt.AlignLeft | Qt.AlignVCenter,
                   tr("день {} ч {} мин").format(h, m))
