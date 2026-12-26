"""Система: процессор, память и место на дисках — полосками, с той же шапкой и плашкой, что у остальных виджетов."""
from lang import tr
import time

import psutil
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter

from core import SHADOW, DesktopWidget, activity, grid, grid_rows, open_uri
from widgets import kit

TOP, ROW = 48, 26   # первая строка под шапкой и шаг строк


def gb(n):
    return tr("{:.0f} ГБ").format(n / 1024 ** 3)


def level(percent):
    """Цвет полоски: спокойный, заметный, тревожный."""
    return kit.RED if percent > 85 else kit.AMBER if percent > 65 else kit.GREEN


class SystemWidget(DesktopWidget):
    key = "system"
    title = tr("Система")
    description = tr("Процессор, память, место на дисках")
    SHAPES = {"full": (tr("Полный"), None), "compact": (tr("Компактный"), None)}

    def __init__(self, **kw):
        super().__init__(**kw)
        self.disks = [p.mountpoint for p in psutil.disk_partitions(all=False)
                      if p.fstype and "cdrom" not in p.opts]
        self.rows = {name: (0.0, "") for name in [tr("ЦП"), tr("Память")] + [d.rstrip("\\") for d in self.disks]}
        self._shown = {name: 0.0 for name in self.rows}
        self._anim = QTimer(self, interval=33, timeout=self._step_anim)
        self.disks_read = 0.0
        psutil.cpu_percent()  # первый вызов всегда 0 — «прогреваем»
        self.timer = QTimer(self, interval=2000, timeout=self.update_stats)
        self.timer.start()
        self.update_stats()
        QTimer.singleShot(350, self, self.update_stats)
        self.apply_shape()

    def visible_rows(self):
        if self.shape() == "compact":
            return {k: self.rows[k] for k in (tr("ЦП"), tr("Память")) if k in self.rows}
        return self.rows

    def apply_shape(self):
        self.fit_rows()

    def fit_rows(self):
        """2 ячейки в ширину, высота — по числу видимых строк, целыми ячейками (с поддержкой масштаба)."""
        shown = self.visible_rows()
        need = TOP + len(shown) * ROW + 10
        w, h = grid(2, 1)[0] + 2 * SHADOW, grid(1, grid_rows(need))[1] + 2 * SHADOW
        self.setFixedSize(w, h)

    def refresh(self):
        self.disks_read = 0.0
        self.update_stats()

    def add_actions(self, menu):
        menu.addAction(tr("Диспетчер задач"), self.double_click)
        menu.addAction(tr("Обновить"), self.refresh)

    def double_click(self):
        open_uri("taskmgr.exe")  # диспетчер задач

    def update_stats(self):
        if activity.paused(self):
            return
        cpu = psutil.cpu_percent()
        self.rows[tr("ЦП")] = (cpu, f"{cpu:.0f}%")
        mem = psutil.virtual_memory()
        self.rows[tr("Память")] = (mem.percent, f"{mem.used / 1024 ** 3:.1f}/{gb(mem.total)}")
        now = time.monotonic()
        if now - self.disks_read >= 30:  # место на дисках меняется медленно, а спрашивать его у Windows — обращение к диску
            self.disks_read = now
            for d in self.disks:
                try:
                    u = psutil.disk_usage(d)
                except OSError:
                    continue
                self.rows[d.rstrip("\\")] = (u.percent, tr("своб. {}").format(gb(u.free)))
        if getattr(self, "preview", False) or not self.isVisible():
            for k, (pct, _) in self.rows.items():
                self._shown[k] = pct
        elif any(abs(self._shown.get(k, 0.0) - pct) > 1.2 for k, (pct, _) in self.rows.items()):
            if not self._anim.isActive():
                self._anim.start()
        else:
            for k, (pct, _) in self.rows.items():
                self._shown[k] = pct
        self.update()

    def _step_anim(self):
        if not self.isVisible():
            self._anim.stop()
            return
        moved = False
        for k, (pct, _) in self.rows.items():
            cur = self._shown.get(k, 0.0)
            diff = pct - cur
            if abs(diff) > 0.4:
                self._shown[k] = cur + diff * 0.38
                moved = True
            else:
                self._shown[k] = pct
        if not moved:
            self._anim.stop()
        self.update()

    def closeEvent(self, event):
        self._anim.stop()
        super().closeEvent(event)

    def state(self):
        cpu, mem = self.rows[tr("ЦП")][0], self.rows[tr("Память")][0]
        if cpu > 85 or mem > 90:
            return tr("перегрузка"), kit.RED
        if cpu > 65 or mem > 80:
            return tr("нагрузка"), kit.AMBER
        return tr("норма"), kit.GREEN

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        shown = self.visible_rows()
        key = (self.shape(), tuple((round(self._shown.get(k, v) * 2), t) for k, (v, t) in shown.items()))
        self.paint_layer(key, self._content)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        fg, dim, track = kit.ink(self)
        x, w = r.left() + 18, r.width() - 36
        label, color = self.state()
        cw = kit.chip(p, r, label, color, bool(self.dark))
        kit.text(p, QRectF(x, r.top() + 14, w - cw - 6, 22), tr("Система"), fg, 16, "Segoe UI Semibold", elide=True)
        name_w, value_w = 68, 92
        for i, (name, (percent, value)) in enumerate(self.visible_rows().items()):
            y = r.top() + TOP + i * ROW
            shown = self._shown.get(name, percent)
            col = level(shown)
            dc = QPointF(x + 3.5, y + 9)
            halo = QColor(col)
            halo.setAlpha(60)
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(dc, 4.5, 4.5)
            p.setBrush(col)
            p.drawEllipse(dc, 2.5, 2.5)
            kit.text(p, QRectF(x + 12, y, name_w - 12, 18), name, fg, 12, "Segoe UI Semibold" if i < 2 else "Segoe UI", elide=True)
            kit.bar(p, QRectF(x + name_w, y + 6, w - name_w - value_w - 10, 6.5), shown / 100, col, track)
            kit.text(p, QRectF(x + w - value_w, y, value_w, 18), value, dim, 12, "Bahnschrift SemiBold",
                     align=Qt.AlignRight | Qt.AlignVCenter)
