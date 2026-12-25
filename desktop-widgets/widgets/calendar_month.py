"""Календарь на месяц: сегодня — синим кружком, выходные — красноватые."""
import skins
from lang import tr
import calendar
from datetime import date, timedelta

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient

from core import DesktopWidget, grid

MONTHS = [tr("Январь"), tr("Февраль"), tr("Март"), tr("Апрель"), tr("Май"), tr("Июнь"),
          tr("Июль"), tr("Август"), tr("Сентябрь"), tr("Октябрь"), tr("Ноябрь"), tr("Декабрь")]
DAYS = [tr("пн"), tr("вт"), tr("ср"), tr("чт"), tr("пт"), tr("сб"), tr("вс")]
FULL_DAYS = [tr("Понедельник"), tr("Вторник"), tr("Среда"), tr("Четверг"), tr("Пятница"), tr("Суббота"), tr("Воскресенье")]
BLUE = skins.ACCENT
RED = QColor("#ff5a5f")


class CalendarWidget(DesktopWidget):
    key = "calendar"
    title = tr("Календарь")
    description = tr("Месяц, сегодня — синим")
    SHAPES = {"month": (tr("Месяц"), grid(2, 2)), "week": (tr("Неделя"), grid(2, 1)), "today": (tr("Сегодня"), grid(1, 1))}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.today = date.today()
        # раз в минуту — не наступил ли новый день
        self.timer = QTimer(self, interval=60 * 1000, timeout=self.check_day)
        self.timer.start()
        self.offset = 0  # листание колесом: на сколько месяцев от текущего
        self._hover_head = False
        self._hover_day = None
        self._day_cells = []
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self._drag is not None:
            return
        pos = event.position() / self.scale()
        head = bool(self.offset and pos.y() < self.card().top() + 40)
        day = next((d for d, rect in self._day_cells if rect.contains(pos)), None)
        if head != self._hover_head or day != self._hover_day:
            self._hover_head = head
            self._hover_day = day
            self.setCursor(Qt.PointingHandCursor if head else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self._hover_head or self._hover_day is not None:
            self._hover_head = False
            self._hover_day = None
            self.unsetCursor()
            self.update()

    def check_day(self):
        if date.today() != self.today:
            self.today = date.today()
            self.update()

    def wheelEvent(self, event):
        """Колесо мыши — листать месяцы."""
        if self.shape() != "month":
            return
        self.offset += -1 if event.angleDelta().y() > 0 else 1
        self.update()

    def click(self, pos):
        """Клик по заголовку — вернуться к сегодняшнему месяцу."""
        if self.offset and pos.y() < self.card().top() + 40:
            self.offset = 0
            self.update()
            return True
        return False

    def shown(self):
        """Какой месяц показан: (год, месяц)."""
        m = self.today.year * 12 + self.today.month - 1 + self.offset
        return m // 12, m % 12 + 1

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card()).adjusted(18, 14, -18, -16)
        dark = bool(self.dark)
        fg = QColor("#ededf0") if dark else QColor("#151517")
        dim = QColor(fg)
        dim.setAlpha(130)
        weekend = QColor(RED)
        weekend.setAlpha(210)
        today = date.today()
        if self.shape() == "today":
            self._day_cells = []
            self._today(p, r, today, fg, dim, weekend)
            return
        if self.shape() == "week":
            self._day_cells = []
            self._week(p, r, today, fg, dim, weekend)
            return
        year, month = self.shown()

        head = QFont("Segoe UI Semibold")
        head.setPixelSize(17)
        p.setFont(head)
        p.setPen(fg)
        p.drawText(QRectF(r.left(), r.top(), r.width(), 24), Qt.AlignLeft | Qt.AlignVCenter, MONTHS[month - 1])
        if self.offset:
            ypill = QRectF(r.right() - 52, r.top() + 1, 52, 22)
            p.setPen(QPen(QColor(BLUE.red(), BLUE.green(), BLUE.blue(), 140 if self._hover_head else 90), 1))
            p.setBrush(QColor(BLUE.red(), BLUE.green(), BLUE.blue(), 58 if self._hover_head else 34))
            p.drawRoundedRect(ypill, 11, 11)
            p.setPen(BLUE.lighter(125) if dark else BLUE.darker(135))
            p.drawText(ypill, Qt.AlignCenter, str(year))
        else:
            p.setPen(dim)
            p.drawText(QRectF(r.left(), r.top(), r.width(), 24), Qt.AlignRight | Qt.AlignVCenter, str(year))

        cw = r.width() / 7
        top = r.top() + 33
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 16 if dark else 85))
        p.drawRoundedRect(QRectF(r.left() - 2, top, r.width() + 4, 20), 8, 8)
        small = QFont("Segoe UI Semibold")
        small.setPixelSize(11)
        p.setFont(small)
        for i, d in enumerate(DAYS):
            p.setPen(weekend if i >= 5 else dim)
            p.drawText(QRectF(r.left() + i * cw, top + 1, cw, 18), Qt.AlignCenter, d)

        weeks = calendar.Calendar().monthdayscalendar(year, month)
        this_month = (year, month) == (today.year, today.month)
        rh = (r.bottom() - top - 24) / max(len(weeks), 5)
        num = QFont("Segoe UI")
        num.setPixelSize(14)
        self._day_cells = []
        for row, week in enumerate(weeks):
            for col, day in enumerate(week):
                if not day:
                    continue
                cell = QRectF(r.left() + col * cw, top + 24 + row * rh, cw, rh)
                self._day_cells.append((day, cell))
                if this_month and day == today.day:
                    self._today_badge(p, cell.center(), min(cw, rh) - 4)
                    bold = QFont(num)
                    bold.setBold(True)
                    p.setFont(bold)
                    p.setPen(QColor("white"))
                else:
                    if self._hover_day == day:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(255, 255, 255, 26 if dark else 110))
                        p.drawEllipse(cell.center(), (min(cw, rh) - 4) / 2, (min(cw, rh) - 4) / 2)
                    p.setFont(num)
                    p.setPen(weekend if col >= 5 else fg)
                p.drawText(cell, Qt.AlignCenter, str(day))

    @staticmethod
    def _today_badge(p, center, diam):
        rad = diam / 2
        halo = QRadialGradient(center, rad + 6)
        c0 = QColor(BLUE)
        c0.setAlpha(105)
        halo.setColorAt(0.0, c0)
        halo.setColorAt(1.0, QColor(BLUE.red(), BLUE.green(), BLUE.blue(), 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(center, rad + 6, rad + 6)
        grad = QLinearGradient(center.x(), center.y() - rad, center.x(), center.y() + rad)
        grad.setColorAt(0.0, skins.ACCENT2)
        grad.setColorAt(1.0, BLUE)
        p.setBrush(grad)
        p.drawEllipse(center, rad, rad)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 115), 1.0))
        p.drawEllipse(center, rad - 0.5, rad - 0.5)

    def _today(self, p, r, today, fg, dim, weekend):
        """Вид «Сегодня»: день недели синим, крупное число, месяц и год."""
        head = QFont("Segoe UI Semibold")
        head.setPixelSize(16)
        p.setFont(head)
        p.setPen(weekend if today.weekday() >= 5 else BLUE)
        p.drawText(QRectF(r.left(), r.top(), r.width(), 22), Qt.AlignLeft | Qt.AlignVCenter,
                   FULL_DAYS[today.weekday()])
        big = QFont("Bahnschrift SemiBold")
        big.setPixelSize(int(r.height() * 0.58))
        p.setFont(big)
        p.setPen(fg)
        p.drawText(QRectF(r.left(), r.top() + 18, r.width(), r.height() - 44), Qt.AlignLeft | Qt.AlignVCenter,
                   str(today.day))
        small = QFont("Segoe UI")
        small.setPixelSize(13)
        p.setFont(small)
        p.setPen(dim)
        p.drawText(QRectF(r.left(), r.bottom() - 22, r.width(), 22), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{MONTHS[today.month - 1]} {today.year}")

    def _week(self, p, r, today, fg, dim, weekend):
        """Вид «Неделя»: месяц и эта неделя, сегодня — синим кружком."""
        head = QFont("Segoe UI Semibold")
        head.setPixelSize(15)
        p.setFont(head)
        p.setPen(fg)
        p.drawText(QRectF(r.left(), r.top(), r.width(), 22), Qt.AlignLeft | Qt.AlignVCenter, MONTHS[today.month - 1])
        p.setPen(dim)
        p.drawText(QRectF(r.left(), r.top(), r.width(), 22), Qt.AlignRight | Qt.AlignVCenter, str(today.year))
        cw = r.width() / 7
        small = QFont("Segoe UI Semibold")
        small.setPixelSize(11)
        num = QFont("Segoe UI")
        num.setPixelSize(15)
        monday = today - timedelta(days=today.weekday())
        for i in range(7):
            day = monday + timedelta(days=i)
            p.setFont(small)
            p.setPen(weekend if i >= 5 else dim)
            p.drawText(QRectF(r.left() + i * cw, r.top() + 30, cw, 16), Qt.AlignCenter, DAYS[i])
            cell = QRectF(r.left() + i * cw, r.top() + 48, cw, r.bottom() - r.top() - 48)
            if day == today:
                self._today_badge(p, cell.center(), min(cw, cell.height()) - 4)
                bold = QFont(num)
                bold.setBold(True)
                p.setFont(bold)
                p.setPen(QColor("white"))
            else:
                p.setFont(num)
                p.setPen(weekend if i >= 5 else fg)
            p.drawText(cell, Qt.AlignCenter, str(day.day))
