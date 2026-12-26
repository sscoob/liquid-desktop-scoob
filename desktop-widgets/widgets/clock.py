from lang import tr

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QFont, QPainter

from core import DesktopWidget, grid, open_uri
from widgets import kit, tz

DAYS = [tr("понедельник"), tr("вторник"), tr("среда"), tr("четверг"), tr("пятница"), tr("суббота"), tr("воскресенье")]
MONTHS = [tr("января"), tr("февраля"), tr("марта"), tr("апреля"), tr("мая"), tr("июня"),
          tr("июля"), tr("августа"), tr("сентября"), tr("октября"), tr("ноября"), tr("декабря")]


class ClockWidget(DesktopWidget):
    key = "clock"
    title = tr("Часы")
    description = tr("Время и дата")
    SHAPES = {"full": (tr("С секундами"), grid(2, 1)), "big": (tr("Крупные"), grid(2, 1)),
              "time": (tr("Только время"), grid(2, 1))}
    _SPEC = {"full": (52, True, True, QFont.Light), "big": (74, False, True, QFont.DemiBold),
             "time": (64, False, False, QFont.Light)}

    def __init__(self, **kw):
        super().__init__(**kw)
        self._time_text = ""
        self._date_text = ""
        self.apply_shape()
        self.timer = QTimer(self, interval=1000, timeout=self.show_time)
        self.timer.start()
        self.show_time()

    def apply_shape(self):
        super().apply_shape()
        self.show_time()

    def double_click(self):
        open_uri("ms-clock:")  # приложение «Часы» Windows

    def add_actions(self, menu):
        tz.add_menu(menu, self)

    def show_time(self):
        now = tz.now(self.cfg)
        _, with_sec, _, _ = self._SPEC[self.shape()]
        t = now.strftime("%H:%M:%S" if with_sec else "%H:%M")
        d = f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}"
        if t != self._time_text or d != self._date_text:
            self._time_text, self._date_text = t, d
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        self.paint_layer((self.shape(), self._time_text, self._date_text), self._content)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card()).adjusted(18, 10, -18, -10)
        fg, dim, _ = kit.ink(self)
        px, _, with_date, weight = self._SPEC[self.shape()]
        tf = QFont("Bahnschrift" if weight == QFont.DemiBold else "Segoe UI Light")
        tf.setPixelSize(px)
        tf.setWeight(weight)
        p.setFont(tf)
        p.setPen(fg)
        if with_date:
            th = r.height() * 0.68
            p.drawText(QRectF(r.left(), r.top() + 4, r.width(), th), Qt.AlignHCenter | Qt.AlignBottom, self._time_text)
            df = QFont("Segoe UI")
            df.setPixelSize(15)
            p.setFont(df)
            p.setPen(dim)
            p.drawText(QRectF(r.left(), r.top() + th + 6, r.width(), r.height() - th - 8),
                       Qt.AlignHCenter | Qt.AlignTop, self._date_text)
        else:
            p.drawText(r, Qt.AlignCenter, self._time_text)
