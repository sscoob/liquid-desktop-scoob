"""Видеокарта: загрузка (кольцо), температура, память, мощность, вентилятор.
Опрос раз в 2 с в фоне. NVIDIA — напрямую из драйвера: сначала NVAPI (nvapi64.dll, +3 МБ), не вышло — nvml.dll
(она тянет библиотеку драйвера на ~22 МБ, и выгрузить её нельзя), нет и её — через nvidia-smi
(без окна консоли). AMD Radeon и Intel — средствами самой Windows (widgets/gpu_any.py), как Диспетчер задач.
Ничего не нашлось — так и пишем."""
from collections import deque
import applog
from lang import tr
import ctypes
import math
import os
import subprocess
import threading

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QConicalGradient, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen

from core import POOL, DesktopWidget, activity, config, grid, open_uri
from widgets import kit

GREEN, AMBER, RED, NVIDIA = QColor("#4ade80"), QColor("#ffb547"), QColor("#ff5a5f"), QColor("#76b900")
BRAND = {"amd": QColor("#ed1c24"), "intel": QColor("#0f7ddb")}  # цвет кольца по марке; остальное — зелёный NVIDIA
BRAND2 = {"amd": QColor("#ff7a59"), "intel": QColor("#38bdf8"), "nvidia": QColor("#a3e635")}
FIELDS = "name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,fan.speed"


class _Util(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _Mem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Mem2(ctypes.Structure):
    """Память v2: «занято» без резерва драйвера — как в nvidia-smi."""
    _fields_ = [("version", ctypes.c_uint), ("total", ctypes.c_ulonglong), ("reserved", ctypes.c_ulonglong),
                ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class Nvml:
    """Библиотека драйвера NVIDIA: то же, что показывает nvidia-smi, но без запуска процесса (доли миллисекунды)."""

    def __init__(self):
        self.lib = self.dev = None
        for path in (os.path.join(os.environ.get("WINDIR", r"C:\Windows"), r"System32\nvml.dll"),
                     os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                  r"NVIDIA Corporation\NVSMI\nvml.dll")):
            try:
                lib = ctypes.CDLL(path)
            except OSError:
                continue
            dev = ctypes.c_void_p()
            if lib.nvmlInit_v2() == 0 and lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)) == 0:
                self.lib, self.dev = lib, dev
                buf = ctypes.create_string_buffer(96)
                lib.nvmlDeviceGetName(dev, buf, 96)
                self.name = buf.value.decode(errors="replace").replace("NVIDIA ", "").replace("GeForce ", "")
                return

    def read(self):
        lib, dev = self.lib, self.dev
        util, mem, temp, power, fan = _Util(), _Mem(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
        ok = lambda code: code == 0  # noqa: E731
        mem2 = _Mem2(ctypes.sizeof(_Mem2) | 2 << 24)
        if hasattr(lib, "nvmlDeviceGetMemoryInfo_v2") and ok(lib.nvmlDeviceGetMemoryInfo_v2(dev, ctypes.byref(mem2))):
            mem = mem2
        elif not ok(lib.nvmlDeviceGetMemoryInfo(dev, ctypes.byref(mem))):
            mem = _Mem()
        return {"name": self.name,
                "load": float(util.gpu) if ok(lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(util))) else None,
                "temp": float(temp.value) if ok(lib.nvmlDeviceGetTemperature(dev, 0, ctypes.byref(temp))) else None,
                "mem": mem.used / 2 ** 20 if mem.total else None,
                "mem_total": mem.total / 2 ** 20 if mem.total else None,
                "power": power.value / 1000 if ok(lib.nvmlDeviceGetPowerUsage(dev, ctypes.byref(power))) else None,
                "fan": float(fan.value) if ok(lib.nvmlDeviceGetFanSpeed(dev, ctypes.byref(fan))) else None}


class Nvapi:
    """NVAPI драйвера NVIDIA — то же, что nvml, но в ~8 раз легче по памяти. Функции берутся по номерам
    через nvapi_QueryInterface (часть — недокументированные, номера те же, что в LibreHardwareMonitor).
    Отличия от nvml: мощность — в % от лимита (ватты считаем по лимиту из nvidia-smi, один раз за запуск),
    вентилятор — в оборотах (процентов NVAPI не отдаёт), память — вместе с резервом драйвера (как в диспетчере
    задач). Чего-то нет — поле None; не удалось главное (загрузка) — ok = False, и опрос идёт через nvml."""

    INIT, ENUM, NAME = 0x0150E828, 0xE5AC921F, 0xCEEE8E9F
    THERMAL, PSTATES, MEMORY = 0xE3640A56, 0x60DED2ED, 0x07F9B368
    FANS, POWER = 0x35AED5E8, 0x0EDCF624E

    def __init__(self):
        self.ok = False
        self.tdp = None  # лимит мощности, Вт
        try:
            api = ctypes.CDLL(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "nvapi64.dll"))
            qi = api.nvapi_QueryInterface
            qi.restype, qi.argtypes = ctypes.c_void_p, [ctypes.c_uint]
            self.fn = {}
            for name, num in (("init", self.INIT), ("enum", self.ENUM), ("name", self.NAME), ("thermal", self.THERMAL),
                              ("pstates", self.PSTATES), ("memory", self.MEMORY), ("fans", self.FANS),
                              ("power", self.POWER)):
                addr = qi(num)
                if addr:
                    argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p] if name == "thermal" else \
                        [ctypes.c_void_p, ctypes.c_void_p]
                    self.fn[name] = ctypes.CFUNCTYPE(ctypes.c_int, *argtypes)(addr)
            if ctypes.CFUNCTYPE(ctypes.c_int)(qi(self.INIT))() != 0:
                return
            gpus, n = (ctypes.c_void_p * 64)(), ctypes.c_uint()
            if self.fn["enum"](gpus, ctypes.byref(n)) != 0 or n.value < 1:
                return
            self.gpu = gpus[0]
            buf = ctypes.create_string_buffer(64)
            self.fn["name"](self.gpu, buf)
            self.name = buf.value.decode(errors="replace").replace("NVIDIA ", "").replace("GeForce ", "")
            self.ok = self._load() is not None
        except (OSError, KeyError, AttributeError):
            self.ok = False

    @staticmethod
    def _buf(words, version):
        """Структура NVAPI как массив слов: в первом — размер и версия."""
        buf = (ctypes.c_uint * words)()
        buf[0] = words * 4 | version << 16
        return buf

    def _load(self):
        buf = self._buf(2 + 16, 1)  # NV_GPU_DYNAMIC_PSTATES_INFO_EX: [ver, flags, (present, %) × 8]
        if self.fn["pstates"](self.gpu, buf) != 0 or not buf[2]:
            return None
        return float(buf[3])  # домен 0 — графика

    def _temp(self):
        buf = self._buf(2 + 3 * 5, 2)  # NV_GPU_THERMAL_SETTINGS_V2: [ver, count, (controller, min, max, °C, target) × 3]
        if self.fn["thermal"](self.gpu, 15, buf) != 0 or not buf[1]:
            return None
        return float(ctypes.c_int(buf[5]).value)

    def _memory(self):
        buf = self._buf(8, 3)  # NV_DISPLAY_DRIVER_MEMORY_INFO_V3, КБ: [ver, всего, …, свободно сейчас (5), …]
        if self.fn["memory"](self.gpu, buf) != 0 or not buf[1]:
            return None, None
        return (buf[1] - buf[5]) / 1024, buf[1] / 1024

    def _fan_rpm(self):
        if "fans" not in self.fn:
            return None
        buf = self._buf(2 + 8 + 32 * 13, 1)  # [ver, count, резерв × 8, (id, об/мин, min, max, уровень, резерв × 8) × 32]
        if self.fn["fans"](self.gpu, buf) != 0 or not buf[1]:
            return None
        return float(buf[11])

    def _power_pct(self):
        if "power" not in self.fn:
            return None
        buf = self._buf(2 + 4 * 4, 1)  # [ver, count, (домен, ?, тысячные %, ?) × 4]; домен 0 — вся карта
        if self.fn["power"](self.gpu, buf) != 0 or not buf[1]:
            return None
        for i in range(min(4, buf[1])):
            if buf[2 + 4 * i] == 0:
                return buf[2 + 4 * i + 2] / 1000
        return None

    def read(self):
        load = self._load()
        if load is None:
            raise OSError(tr("NVAPI не отдаёт загрузку"))
        mem, total = self._memory()
        pct = self._power_pct()
        if pct is not None and self.tdp is None:
            cache = config.section("gpu").get("tdp_cache")
            cached = cache.get(self.name) if isinstance(cache, dict) else None
            if isinstance(cached, (int, float)) and cached > 0:
                self.tdp = float(cached)
            else:
                self.tdp = power_limit() or 0
                if self.tdp > 0:
                    if not isinstance(cache, dict):
                        cache = {}
                        config.section("gpu")["tdp_cache"] = cache
                    cache[self.name] = self.tdp
                    config.save()
        return {"name": self.name, "load": load, "temp": self._temp(), "mem": mem, "mem_total": total,
                "power": pct * self.tdp / 100 if pct is not None and self.tdp else None,
                "power_pct": pct, "fan": None, "fan_rpm": self._fan_rpm()}


def power_limit():
    """Лимит мощности карты, Вт (NVAPI даёт мощность в % от него) — один раз через nvidia-smi."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=power.limit", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4, creationflags=0x08000000).stdout
        return float(out.strip().splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


NVAPI = None
NVML = None
GENERIC = None


def generic():
    """Видеокарта любой марки через Windows (AMD, Intel; NVIDIA без её утилит) -> dict или None."""
    global GENERIC
    if GENERIC is None:
        from widgets import gpu_any
        GENERIC = gpu_any.Generic()
    if GENERIC.ok:
        try:
            return GENERIC.read()
        except Exception as _err:
            applog.error("gpu.generic", _err)
            GENERIC.ok = False
    return None


def query():
    """-> dict или {"error": "..."}."""
    global NVML, NVAPI
    if NVAPI is None:
        NVAPI = Nvapi()
    if NVAPI.ok:
        try:
            return NVAPI.read()
        except Exception as _err:
            # бывает на ноутбуках с двумя картами (NVIDIA спит) — не ошибка, просто берём цифры другим путём
            applog.warn(f"видеокарта: NVAPI не отдал данные ({_err}) — читаю через NVML/Windows")
            NVAPI.ok = False  # драйвер обновился и т.п. — дальше через nvml
    if NVML is None:
        NVML = Nvml()
    if NVML.lib is not None:
        try:
            return NVML.read()
        except Exception as _err:
            applog.error("gpu.query", _err)
            NVML.lib = None  # драйвер обновился и т.п. — дальше по-старому
    # драйвера NVIDIA нет — карта другой марки (AMD Radeon, Intel): цифры даёт сама Windows
    if GENERIC is not None and GENERIC.ok and GENERIC.vendor != "nvidia":
        data = generic()
        if data:
            return data
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={FIELDS}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4, creationflags=0x08000000).stdout
    except (OSError, subprocess.SubprocessError):
        return generic() or {"error": tr("видеокарта не отвечает")}
    line = out.strip().splitlines()[0] if out.strip() else ""
    parts = [s.strip() for s in line.split(",")]
    if len(parts) < 7:
        return generic() or {"error": tr("видеокарта не отвечает")}

    def num(s):
        try:
            return float(s)
        except ValueError:
            return None

    name = parts[0].replace("NVIDIA ", "").replace("GeForce ", "")
    return {"name": name, "load": num(parts[1]), "temp": num(parts[2]), "mem": num(parts[3]),
            "mem_total": num(parts[4]), "power": num(parts[5]), "fan": num(parts[6])}


def heat(t):
    return GREEN if t is None or t < 65 else AMBER if t < 80 else RED


class GpuWidget(DesktopWidget):
    key = "gpu"
    title = tr("Видеокарта")
    description = tr("Загрузка, температура и память GPU")
    SHAPES = {"full": (tr("Полный"), grid(2, 1)), "ring": (tr("Кольцо"), grid(1, 1))}
    loaded = Signal(object)

    def __init__(self, **kw):
        super().__init__(**kw)
        self.apply_shape()
        self.data = None
        self.fetching = False  # не busy: так у DesktopWidget зовётся «стекло считается»
        self._history = deque(maxlen=24)
        self._disp = None
        self._anim = QTimer(self, interval=33, timeout=self._step_anim)
        self.loaded.connect(self.on_data)
        self.timer = QTimer(self, interval=2000, timeout=self.refresh)
        self.timer.start()
        self.refresh()

    def refresh(self):
        if not self.fetching and not activity.paused(self):  # в игре не дёргаем драйвер: виджета всё равно не видно
            self.fetching = True
            POOL.submit(self._fetch)

    def _fetch(self):
        data = query()
        try:
            self.loaded.emit(data)
        except RuntimeError:  # виджет уже закрыли
            pass

    def on_data(self, data):
        self.fetching = False
        if data and "error" not in data:
            load = float(data.get("load") or 0.0)
            self._history.append(load)
            target = (load, float(data.get("temp") or 0.0), float(data.get("mem") or 0.0))
            if self._disp is None or getattr(self, "preview", False):
                self._disp = list(target)
            elif any(abs(a - b) > 1.0 for a, b in zip(self._disp, target)):
                if not self._anim.isActive():
                    self._anim.start()
            else:
                self._disp = list(target)
        if data != self.data:
            self.data = data
            self.update()

    def _step_anim(self):
        d = self.data
        if not d or "error" in d or self._disp is None or not self.isVisible():
            self._anim.stop()
            return
        target = (float(d.get("load") or 0.0), float(d.get("temp") or 0.0), float(d.get("mem") or 0.0))
        moved = False
        for i, t in enumerate(target):
            diff = t - self._disp[i]
            if abs(diff) > 0.4:
                self._disp[i] += diff * 0.38
                moved = True
            else:
                self._disp[i] = t
        if not moved:
            self._anim.stop()
        self.update()

    def closeEvent(self, event):
        self._anim.stop()
        super().closeEvent(event)

    def double_click(self):
        open_uri("taskmgr.exe")

    def paintEvent(self, event):
        super().paintEvent(event)  # стекло
        d = self.data or {}
        if not d or "error" in d:
            key = ("err", self.shape(), d.get("error"))
        else:
            disp = self._disp if (self._disp is not None and not getattr(self, "preview", False)) else (
                float(d["load"] or 0.0), float(d["temp"] or 0.0), float(d["mem"] or 0.0)
            )
            key = (self.shape(), round(disp[0] * 2), round(disp[1] * 2), round(disp[2]),
                   d.get("power"), d.get("power_pct"), d.get("fan"), d.get("fan_rpm"),
                   d.get("name"), tuple(round(v) for v in self._history))
        self.paint_layer(key, self._draw_gpu)

    def _draw_gpu(self, p):
        r = QRectF(self.card())
        dark = bool(self.dark)
        fg, dim, track = kit.ink(self)
        d = self.data or {}
        if not d or "error" in d:
            p.setPen(dim)
            p.drawText(r, Qt.AlignCenter, d.get("error", tr("загрузка…")) if d else tr("загрузка…"))
            return
        disp = self._disp if (self._disp is not None and not getattr(self, "preview", False)) else (
            float(d["load"] or 0.0), float(d["temp"] or 0.0), float(d["mem"] or 0.0)
        )
        load = max(0.0, min(100.0, disp[0]))
        t_val = disp[1] if d["temp"] is not None else None
        mem_val = disp[2] if d["mem"] is not None else 0.0

        # слева: объёмное кольцо загрузки с делениями и свечением
        if self.shape() == "ring":
            tile = r.adjusted(14, 14, -14, -14)
        else:
            side = r.height() - 52
            tile = QRectF(r.left() + 14, r.center().y() - side / 2 - 7, side, side)
        c, R = tile.center(), tile.width() / 2 - 10
        vendor = d.get("vendor", "nvidia")
        c1 = RED if load >= 92 else AMBER if load >= 80 else BRAND.get(vendor, NVIDIA)
        c2 = AMBER if load >= 92 else QColor("#fde047") if load >= 80 else BRAND2.get(vendor, QColor("#a3e635"))

        # Subtle inner dial ticks inside the gauge ring
        tick_r0, tick_r1 = R - 9.0, R - 13.0
        for i in range(24):
            ang = -math.pi / 2 + 2 * math.pi * i / 24
            active = (i / 24.0) * 100.0 <= load and load > 0
            tc = QColor(c2 if active else fg)
            tc.setAlpha(155 if active else (34 if dark else 40))
            p.setPen(QPen(tc, 1.3 if i % 6 == 0 else 1.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c.x() + math.cos(ang) * tick_r0, c.y() + math.sin(ang) * tick_r0),
                       QPointF(c.x() + math.cos(ang) * tick_r1, c.y() + math.sin(ang) * tick_r1))

        kit.ring(p, c, R, load / 100.0, c1, track, width=11, color2=c2)
        big = QFont("Bahnschrift SemiBold")
        big.setPixelSize(int(R * 0.54))
        p.setFont(big)
        p.setPen(fg)
        p.drawText(QRectF(c.x() - R, c.y() - R * 0.44, 2 * R, R * 0.6), Qt.AlignCenter, f"{load:.0f}%")
        tiny = QFont("Segoe UI")
        tiny.setPixelSize(11)
        p.setFont(tiny)
        p.setPen(dim)
        p.drawText(QRectF(c.x() - R, c.y() + R * 0.2, 2 * R, 16), Qt.AlignCenter,
                   "GPU" if self.shape() == "full" else f"{d['temp']:.0f}°" if d["temp"] is not None else "GPU")
        if self.shape() == "ring":
            return

        # справа: заголовок, чип температуры, градиентные полоски, стеклянные плашки мощности и вентилятора
        x = tile.right() + 14
        w = r.right() - 16 - x
        t = d["temp"]
        chip, color = (tr("горячая"), RED) if t and t >= 80 else (tr("тёплая"), AMBER) if t and t >= 65 else (tr("холодная"), GREEN)
        cw = kit.chip(p, r, chip, color, dark)
        title = QFont("Segoe UI Semibold")
        title.setPixelSize(16)
        p.setFont(title)
        p.setPen(fg)
        p.drawText(QRectF(x, r.top() + 14, w - cw - 6, 22), Qt.AlignLeft | Qt.AlignVCenter, tr("Видеокарта"))
        p.setFont(tiny)
        p.setPen(dim)
        p.drawText(QRectF(x, r.top() + 36, w, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetricsF(tiny).elidedText(d["name"], Qt.ElideRight, w))
        total = d["mem_total"] or 1
        self._bar(p, x, r.top() + 56, w, tr("Температура"),
                  f"{t:.0f}°" if t is not None else "—", (t_val or 0), heat(t), fg, dim, track)
        self._bar(p, x, r.top() + 87, w, tr("Память"),
                  f"{mem_val / 1024:.1f}/{total / 1024:.0f} " + tr("{:.0f} ГБ").format(0).split()[-1],
                  mem_val / total * 100, QColor("#60a5fa"), fg, dim, track)

        if d["power"] is not None:
            power = tr("{:.0f} Вт").format(d['power'])
        elif d.get("power_pct") is not None:  # NVAPI без лимита в ваттах — доля от лимита
            power = f"{d['power_pct']:.0f}%"
        else:
            power = "—"
        if d.get("fan_rpm") is not None:  # NVAPI: обороты (процентов он не отдаёт)
            fan = tr("{:.0f} об/мин").format(d['fan_rpm'])
        else:
            fan = f"{d['fan']:.0f}%" if d["fan"] is not None else "—"

        pill_gap = 8.0
        pill_w = (w - pill_gap) / 2
        pill_h = 34.0
        pill_y = r.bottom() - 46.0
        pill_bg = QColor(255, 255, 255, 18 if dark else 110)
        pill_edge = QColor(255, 255, 255, 30 if dark else 160)
        num = QFont("Bahnschrift SemiBold")
        num.setPixelSize(14)
        sub_f = QFont("Segoe UI")
        sub_f.setPixelSize(10)
        for i, (value, label) in enumerate(((power, tr("мощность")), (fan, tr("вентилятор")))):
            pr = QRectF(x + i * (pill_w + pill_gap), pill_y, pill_w, pill_h)
            p.setPen(QPen(pill_edge, 1.0))
            p.setBrush(pill_bg)
            p.drawRoundedRect(pr, 9, 9)
            p.setFont(num)
            p.setPen(fg)
            p.drawText(QRectF(pr.left() + 8, pr.top() + 2, pr.width() - 16, 17), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetricsF(num).elidedText(value, Qt.ElideRight, pr.width() - 16))
            p.setFont(sub_f)
            p.setPen(dim)
            p.drawText(QRectF(pr.left() + 8, pr.top() + 18, pr.width() - 16, 13), Qt.AlignLeft | Qt.AlignVCenter, label)

        # Subtle live GPU load mini sparkline tucked cleanly under the ring
        if len(self._history) >= 2:
            sp = QRectF(tile.left() + 10, r.bottom() - 26, tile.width() - 20, 14)
            vals = list(self._history)
            pts = [QPointF(sp.left() + sp.width() * i / max(1, len(vals) - 1),
                           sp.bottom() - sp.height() * max(0.05, min(1.0, v / 100.0))) for i, v in enumerate(vals)]
            path = QPainterPath(pts[0])
            for a, b in zip(pts, pts[1:]):
                mx = (a.x() + b.x()) / 2
                path.cubicTo(QPointF(mx, a.y()), QPointF(mx, b.y()), b)
            fill = QPainterPath(path)
            fill.lineTo(pts[-1].x(), sp.bottom())
            fill.lineTo(pts[0].x(), sp.bottom())
            fill.closeSubpath()
            fg_grad = QLinearGradient(0, sp.top(), 0, sp.bottom())
            fc1, fc2 = QColor(c2), QColor(c2)
            fc1.setAlpha(72 if dark else 60)
            fc2.setAlpha(4)
            fg_grad.setColorAt(0.0, fc1)
            fg_grad.setColorAt(1.0, fc2)
            p.setPen(Qt.NoPen)
            p.setBrush(fg_grad)
            p.drawPath(fill)
            sc = QColor(c2)
            sc.setAlpha(190 if dark else 175)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(sc, 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            glow_dot = QColor(c2)
            glow_dot.setAlpha(95)
            p.setBrush(glow_dot)
            p.drawEllipse(pts[-1], 3.8, 3.8)
            p.setBrush(c2)
            p.drawEllipse(pts[-1], 2.0, 2.0)

    @staticmethod
    def _bar(p, x, y, w, label, value_text, pct, color, fg, dim, track):
        f = QFont("Segoe UI")
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(dim)
        p.drawText(QRectF(x, y, w * 0.55, 15), Qt.AlignLeft | Qt.AlignVCenter, label)
        vf = QFont("Bahnschrift SemiBold")
        vf.setPixelSize(12)
        p.setFont(vf)
        p.setPen(fg)
        p.drawText(QRectF(x, y, w, 15), Qt.AlignRight | Qt.AlignVCenter, value_text)
        kit.bar(p, QRectF(x, y + 18, w, 6.5), max(0.0, min(1.0, pct / 100.0)), color, track)
