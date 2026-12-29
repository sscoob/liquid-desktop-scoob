# Liquid Desktop — © 2026 Hirtou (https://github.com/Hirtou) · MIT License
"""Динамический остров — как «Жидкое облако» в ColorOS 17: капсула из тёмного стекла вверху по центру главного экрана.

Пока ничего не происходит, её нет. Появляется, когда что-то идёт: музыка, таймер, помидор, Claude работает или ждёт
ответа; на пару секунд — громкость, «скопировано», Caps Lock, смена устройства звука.
Наведи мышь (или кликни) — перетекает в карточку с кнопками. Колесо над островом — громкость.
Сменился трек, Claude закончил или спрашивает, таймер дозвенел, помидор готов — раскрывается сама.
Два дела сразу — второе отделяется каплей справа (клик по ней — поменять местами). В игре на весь экран прячется.

Как в ColorOS 17: стекло размывает то, что под ним; по кромке свет (ярче снизу); вокруг — свечение цветом дела,
при касании вспыхивает; по нажатию расходится волна; по прогрессу музыки бежит свет.
Движение — на пружинах: ширина и высота догоняют цель по-разному, капля отрывается с перемычкой.
"""
import applog
import lang
from lang import tr
import ctypes
import math
import os
import sys
import threading
import time
import winsound
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QPointF, QProcess, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QApplication, QMenu, QWidget


def _menu_style(dark=True):
    acc = QColor(skins.ACCENT)
    acc_bg = f"rgba({acc.red()}, {acc.green()}, {acc.blue()}, {195 if dark else 220})"
    acc_fg = "#0b0b0e" if (0.299 * acc.red() + 0.587 * acc.green() + 0.114 * acc.blue()) > 152 else "#ffffff"
    if dark:
        bg, fg, dim, border, sep = "#1b1c22", "#f2f3f7", "#858894", "#353744", "#2e303b"
    else:
        bg, fg, dim, border, sep = "#f7f8fc", "#15161c", "#747887", "#d3d7e2", "#e2e5ee"
    return (
        f"QMenu {{ background-color: {bg}; color: {fg}; border: 1px solid {border}; padding: 6px 4px; font-size: 13px; }}"
        f"QMenu::item {{ padding: 6px 26px 6px 26px; border-radius: 6px; margin: 1px 4px; background: transparent; }}"
        f"QMenu::item:selected {{ background-color: {acc_bg}; color: {acc_fg}; }}"
        f"QMenu::item:disabled {{ color: {dim}; background: transparent; }}"
        f"QMenu::separator {{ height: 1px; background: {sep}; margin: 5px 10px; }}"
        f"QMenu::indicator {{ width: 14px; height: 14px; left: 8px; }}"
    )


def _make_menu(dark=True):
    menu = QMenu()
    menu.setAttribute(Qt.WA_TranslucentBackground, False)
    menu.setStyleSheet(_menu_style(dark))
    return menu

import agents as ag
from bridge import SERVER as WIDGETS_SERVER
import hangup
import screen
import wicons
import sense
import skins
from bridge import (Audio, focus_cfg, focus_left, focus_length, focus_today, open_hoversage, settings,
                    timer_cfg, timer_left, widgets)
from media import Media, YT_MUSIC_URL, accent, glyph, player_uri, toggle_glyph

POOL = ThreadPoolExecutor(max_workers=1)
# окно с запасом под самую большую карточку и свечение; пустое место пропускает мышь.
# Ширина — с большим запасом (пользователь: «больше»): самый широкий ряд сейчас ~690 — подсказка о треке при
# тексте 140% + пилюля погоды слева + звонок справа; остальное — место под новые пилюли
WIN_W, WIN_H = 1100, 200
TOP = 8                  # отступ капсулы от верха экрана
H = 36                   # высота капсулы
GAP = 8                  # между капсулой и каплей второго дела
LINE_W, LINE_H = 110, 5  # остров «линией» (настройка "line"): свёрнутый — тонкая полоска
LINE_TOP = 2  # линия прижата к самому верху экрана: под ней вкладки браузера и их крестики — не перекрывать
# нажать, чтобы раскрыть линию, можно только по ней самой и над ней (до края экрана: мышь туда «упирается»).
# Раньше поле было шире линии и на 6 точек ниже — закрывало крестик вкладки в браузере
SWIPE = 18               # смах вверх на столько точек — остров сворачивается в линию
SWAP_T = 0.5             # перелёт капли в центр, с
CALL_PILL_W = 92         # звонок вторым делом — пилюля справа: трубка и время
CLOCK_PILL_W = 64        # время («Всегда показывать») каплей справа — пилюля под «13:01»
WPILL_W = 74             # пилюля погоды слева от капсулы
SNAP_SECONDS = 3.0       # после клавиши скриншота остров виден снимкам
FG = QColor("#f4f4f7")          # текст; светлая тема меняет палитру (set_palette)
DIM = QColor(244, 244, 247, 135)
INV = QColor("#0a0a0e")         # значок на светлой круглой кнопке (⏯)
DARK = True

# стекло по умолчанию — как у виджетов: акрил, размытие 6, замутнение 50, заливка 62, тёмная тема
LOOK_DEFAULT = {"acrylic": True, "blur": 6, "haze": 50, "fill": 62, "theme": "dark"}
TO_LIGHT, TO_DARK = 0.40, 0.34  # авто: фон светлее — светлая тема, темнее — тёмная (между — как была)


def set_palette(dark):
    global FG, DIM, INV, DARK
    DARK = dark
    if dark:
        FG, DIM, INV = QColor("#f4f4f7"), QColor(244, 244, 247, 135), QColor("#0a0a0e")
    else:
        FG, DIM, INV = QColor("#151517"), QColor(21, 21, 23, 140), QColor("#f6f6f8")


def soft(a):
    """Полупрозрачная подложка (дорожка ползунка, кнопка): белая на тёмном стекле, чёрная на светлом."""
    return QColor(255, 255, 255, a) if DARK else QColor(0, 0, 0, int(a * 0.8))
ORANGE, RED, GREEN, YELLOW = QColor("#ff9f0a"), QColor("#ff453a"), QColor("#30d158"), QColor("#ffd60a")
TOMATO, BLUE = QColor("#ff6b5a"), QColor("#4c8dff")
WORK = ("think", "read", "edit", "run", "web", "greet", "oops")

# размер капсулы: (дело, раскрыта) -> (ширина, высота)
SIZES = {("music", False): (236, H), ("music", True): (384, 156), ("music", "mini"): (372, H),
         ("timer", False): (164, H), ("timer", True): (364, 100),
         ("focus", False): (172, H), ("focus", True): (364, 100),
         ("agent", False): (236, H), ("agent", True): (396, 118),
         ("call", False): (204, H), ("call", True): (372, 100),
         ("privacy", False): (236, H), ("privacy", True): (236, H),
         ("weather", False): (116, H), ("weather", True): (384, 164),
         ("hoversage", False): (152, H), ("hoversage", True): (396, 152),
         ("clock", False): (116, H), ("clock", True): (262, H),
         ("newyear", False): (150, H), ("newyear", True): (384, 132)}  # «Всегда показывать»: время, наведи — и дата
# короткие сообщения: ширина; не раскрываются
TOASTS = {"volume": 270, "brightness": 270, "clip": 300, "caps": 196, "device": 290, "island": 260,
          "weather": 300, "layout": 196, "quota": 360, "battery": 288, "shot": 340, "notif": 392}
TOAST_H = {"shot": 88, "notif": 68}     # скриншот — с крупным превью
HANGUP = QColor("#ff3b30")      # красная «сбросить звонок»
MIC, CAM = QColor("#ff9f0a"), QColor("#30d158")   # точки «микрофон / камера в работе», как на айфоне
HOTKEY_ID = 1
GOLD = QColor("#ffcf5a")
# Новый год (10.12.2026): последняя минута года — отсчёт, полночь — салют в капсуле.
# Для проверки: ISLAND_NY_TEST=N — часы острова считают, что до полуночи N секунд (с момента запуска).
NY_SHIFT = 0.0
if os.environ.get("ISLAND_NY_TEST"):
    try:
        from datetime import datetime as _dt
        _n = _dt.now()
        _mid = _dt(_n.year + 1, 1, 1)
        NY_SHIFT = (_mid - _n).total_seconds() - float(os.environ["ISLAND_NY_TEST"])
    except ValueError:
        NY_SHIFT = 0.0


FONT_K = 1.0  # размер текста (настройка «Размер текста», 80–140%)
_fonts = {}


def font(size, family="Segoe UI Semibold"):
    """Шрифт нужного размера с учётом настройки; одинаковые не создаём заново каждый кадр."""
    key = (size, family, FONT_K)
    f = _fonts.get(key)
    if f is None:
        f = _fonts[key] = QFont(family)
        f.setPixelSize(max(6, round(size * FONT_K)))
    return f


def set_font_scale(k):
    global FONT_K
    FONT_K = max(0.8, min(1.4, k))
    _fonts.clear()


def mmss(sec):
    sec = max(0, int(math.ceil(sec)))
    h, rest = divmod(sec, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def fmt_temp(val):
    """Format temperature cleanly: +29° in Russian, 29° in English/international, -5° everywhere."""
    t = round(val)
    if lang.LANG == "ru" and t > 0:
        return f"+{t}°"
    return f"{t}°"


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def with_alpha(color, a):
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def elide(text, f, w):
    return QFontMetricsF(f).elidedText(text, Qt.ElideRight, w)


class Spring:
    """Пружина: капсула растягивается и мягко садится на место, как в ColorOS.
    zeta — затухание: 1 — без перелёта, меньше — чуть «отыгрывает»; жёсткость k можно менять на ходу."""

    def __init__(self, value, k=300.0, zeta=0.86):
        self.x = self.target = float(value)
        self.v = 0.0
        self.zeta = zeta
        self.k = k

    @property
    def c(self):
        return 2 * self.zeta * math.sqrt(self.k)

    def set(self, target):
        self.target = float(target)

    def jump(self, value):
        self.x = self.target = float(value)
        self.v = 0.0

    def step(self, dt):
        """Шаг; False — уже на месте."""
        if self.x == self.target and self.v == 0:
            return False
        n = max(1, math.ceil(dt / 0.004))  # мелкие шаги — движение ровное при любом такте
        c = self.c
        for _ in range(n):
            a = self.k * (self.target - self.x) - c * self.v
            self.v += a * dt / n
            self.x += self.v * dt / n
        if abs(self.target - self.x) < 0.02 and abs(self.v) < 0.3:
            self.x, self.v = self.target, 0.0
        return True


class VSync(QObject):
    """Фоновый поток ждёт следующий кадр монитора (DwmFlush) и зовёт главный поток — анимация кадр в кадр
    с монитором (180 Гц — каждые 5.6 мс). Работает только пока капсула движется; кадр не готов — новый не шлём."""

    tick = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.running = False
        self.pending = False
        self.wake = threading.Event()
        self.dwm = ctypes.WinDLL("dwmapi")
        threading.Thread(target=self.loop, daemon=True).start()

    def start(self):
        self.running = True
        self.wake.set()

    def stop(self):
        self.running = False
        self.wake.clear()

    def loop(self):
        while True:
            self.wake.wait()
            t = time.perf_counter()
            if self.dwm.DwmFlush() != 0 or time.perf_counter() - t < 0.001:
                time.sleep(0.005)  # композиция выключена — хотя бы ~200 кадров/с по часам
            if self.running and not self.pending:
                self.pending = True
                try:
                    self.tick.emit()
                except RuntimeError:
                    return


class Island(QWidget):
    bg_ready = Signal(object)
    hung = Signal(object)        # сброс звонка закончился: (exe, нажатая кнопка или None)

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setWindowTitle(tr("Динамический остров"))
        hz = QApplication.primaryScreen().refreshRate() or 60
        self.frame = max(5, round(1000 / hz))  # мс на кадр движения: 180 Гц — 6 мс, каждый кадр монитора свой
        self.w, self.h = Spring(H, 300, 0.84), Spring(H, 240, 0.86)
        self.bubble = Spring(0, 220, 0.72)    # 0..1 — капля второго дела (чуть перелетает — «отрывается»)
        self.bubble2 = Spring(0, 220, 0.72)   # 0..1 — вторая капля справа: третье дело (звонок + работающий Клод)
        self.want_bubble2 = False
        self.bub_w, self.bub2_w = Spring(H), Spring(H)
        self.bubble2_rect = QRectF()
        self.swap = None                      # перелёт в центр: (начало, откуда — прямоугольник, какое дело)
        self.want_bubble = False              # второе дело есть — капля выйдет, когда капсула свёрнута
        self.wbub = Spring(0, 220, 0.72)      # 0..1 — пилюля погоды слева
        self.want_wpill = False
        self.wpill_rect = QRectF()
        self.alpha = Spring(0, 200, 1.0)      # появление / исчезновение
        self.glow = Spring(0, 120, 1.0)       # свечения вокруг больше нет; держим, чтобы не трогать логику «зовёт»
        self.flash = 0.0                      # вспышка при касании, гаснет сама
        self.ripples = []                     # волны: (центр, когда, цвет)
        self.view = None                      # (дело, раскрыта) — что нарисовано
        self.old_view = None                  # прошлый вид — растворяется, пока проявляется новый
        self.fade = 1.0
        self.music = None
        self.cover_key = None
        self.color = None
        self.last_play = 0.0
        self.agents = ag.Agents(widgets.dir)  # AI-помощники: кто что делает (их хуки пишут в папку виджетов)
        self.agent = (None, None, {})         # (кто, состояние, данные) — кого показываем
        self.agent_prev = None
        self.paused_at = None
        self.done_seen = None
        self.focus_prev = None
        self.focus_paused_at = None
        self.focus_ready_until = 0.0
        self.peek_kind, self.peek_until = None, 0.0
        self.mini_until = 0.0                 # до когда показывать «сменился трек» (капсула с названием)
        self.hover = False
        self.pinned = None
        self.items = []                       # дела по важности: [(дело, состояние), ...]
        self.buttons = {}
        self.bars = {}                        # ползунки: имя -> полоска (перемотка, громкость)
        self.drag, self.drag_value = None, 0.0  # какой ползунок тянут и куда (0..1)
        self._cursor_pos = None               # позиция курсора над островом (для подсветки кнопок и кромки)
        self.bubble_rect = QRectF()
        self.last_step = time.monotonic()
        self.bg = None                        # размытое то, что под островом
        self.bg_busy = False
        self.look = {}                        # настройки стекла сейчас (refresh_look)
        self.auto_dark = True                 # авто-тема: тёмная ли по фону под островом
        self.bg_gen = 0                       # номер снимка под островом (для кэша стекла)
        self.snap_timer = QTimer(self, singleShot=True, interval=int(SNAP_SECONDS * 1000), timeout=self.apply_capture)
        self.toast = None                     # короткое сообщение: {"kind", "until", ...}
        self.audio = Audio()
        self.vol = self.audio.read()
        self.audio_checked = time.monotonic()
        self.comet = skins.Morph()            # полоска перемотки: комета <-> точка
        self.caps = screen.caps_lock()
        self.started = time.monotonic()
        self.weather_key = None
        self.sense = sense.Watcher()          # микрофон / камера / звонок — в своём потоке
        self.call_prev = None
        self.lv_them = self.lv_me = 0.0       # сглаженная громкость звонка (собеседники / ты)
        self.layout_prev = sense.layout()
        self.shot_key_at = -1e9               # когда жали PrtSc / Win+Shift+S
        self.bg_ready.connect(self.on_bg)
        self.hung.connect(self.on_hung)
        self.hanging = 0.0                    # когда нажали «сбросить» — кнопка пока бледная
        self.wx = None                        # сводка погоды (виджет «Погода»), когда на острове больше ничего
        self.hs_summary = None                # сводка AI-лимитов из Hoversage
        self.hs_alerts_seen = set()
        self.hs_seeded = False
        self.power_prev = None
        self.power_checked = 0.0
        self.power_warned = set()
        self.brightness_val = sense.display_brightness()
        self._recovering = False
        QApplication.clipboard().dataChanged.connect(self.on_clip)
        Media.get().changed.connect(self.on_media)
        self.hook = screen.watch_screenshot_keys(self.on_screenshot)
        self.poller = QTimer(self, interval=250, timeout=self.poll)
        self.poller.start()
        # ореол свечения (темы «Неон», «Кастомная») — почти прозрачные пиксели вокруг капсулы, но Windows всё равно
        # отдаёт клики по ним острову: клик рядом (по вкладке браузера) раскрывал остров. Пока мышь не над самой
        # капсулой, окно пропускает мышь насквозь
        self.pass_through = False
        self.pass_timer = QTimer(self, interval=40, timeout=self.update_pass_through)
        self.pass_timer.start()
        self.bg_timer = QTimer(self, interval=700, timeout=self.grab_bg)
        # окна открылись/закрылись под островом — стекло сразу, и ещё раз после анимации окна
        self.bg_again, self.bg_kicked = False, 0.0
        self.bg_follow0 = QTimer(self, singleShot=True, interval=50, timeout=self.grab_bg)  # окно успело нарисоваться
        self.bg_follow1 = QTimer(self, singleShot=True, interval=150, timeout=self.grab_bg)
        self.bg_follow2 = QTimer(self, singleShot=True, interval=420, timeout=self.grab_bg)
        self.win_hooks = []  # подписка на окна — только пока остров виден и с акрилом (update_hooks)
        self.anim = QTimer(self, interval=self.frame, timeout=self.step, timerType=Qt.PreciseTimer)
        self.vsync = VSync(self)
        self.vsync.tick.connect(self.on_vsync)
        self.enter_timer = QTimer(self, singleShot=True, interval=120, timeout=self.confirm_hover)
        self.leave_timer = QTimer(self, singleShot=True, interval=450, timeout=lambda: self.set_hover(False))
        self.anim.setInterval(self.frame)
        self.sync_monitor()
        app_inst = QApplication.instance()
        app_inst.primaryScreenChanged.connect(lambda _s: self.sync_monitor())
        app_inst.screenAdded.connect(lambda _s: self.sync_monitor())
        app_inst.screenRemoved.connect(lambda _s: self.sync_monitor())
        # горячая клавиша «спрятать / вернуть» (в config.json: "hotkey", например "ctrl+alt+i" или "win+shift+f9")
        self.hotkey = settings.get("hotkey", "ctrl+alt+i")
        self.hotkey_ok = screen.register_hotkey(int(self.winId()), HOTKEY_ID, self.hotkey)
        if not self.hotkey_ok:
            print(f"горячая клавиша {self.hotkey} не назначена: занята другой программой или не разобрана",
                  file=sys.stderr)
        self.refresh_look(force=True)  # стекло, тема, размер текста — до первого показа
        self.warm_up()
        self.poll()

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            if screen.is_hotkey(message, HOTKEY_ID):
                self.toggle()
                return True, 0
            if screen.is_display_recovery(message) and not self._recovering:
                self._recovering = True
                QTimer.singleShot(250, self.recover_display)
        return False, 0

    def recover_display(self):
        """Recover cleanly after Explorer restart, GPU driver reset, display change, or sleep wake."""
        self._recovering = False
        screen.reset_caches()
        self.sync_monitor(force=True)
        self.apply_capture()
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.hide()
            tray.show()
        if self.isVisible():
            self.grab_bg()
            self.update()

    @property
    def is_dark(self):
        return bool(DARK)

    def open_settings(self):
        """Настройки острова — в общем окне виджетов, раздел «Остров» (своего окна у острова больше нет).
        Виджеты не запущены — запустить их сразу на этом разделе."""
        import ipc
        if ipc.alive(WIDGETS_SERVER):  # без ожидания в главном потоке (см. ipc.py)
            ipc.send(WIDGETS_SERVER, b"section island")
            return
        main = os.path.join(widgets.dir, "main.py")
        if os.path.isfile(main):
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            QProcess.startDetached(pyw if os.path.isfile(pyw) else sys.executable, [main, "--section", "island"],
                                   widgets.dir)

    def toggle(self):
        """Горячая клавиша: спрятать остров или вернуть (вернули — коротко «Остров включён»)."""
        on = not self.enabled()
        self.set_enabled(on)
        if on:
            self.show_toast("island", 1.4)

    def target_screen(self):
        """Resolve configured monitor ('primary', 'cursor', or '0', '1', ...) with safe primary fallback."""
        screens = QApplication.screens()
        prim = QApplication.primaryScreen() or (screens[0] if screens else None)
        mode = str(settings.get("monitor", "primary") or "primary").lower()
        if mode == "cursor":
            at = QApplication.screenAt(QCursor.pos())
            return at if at is not None else prim
        if mode.isdigit():
            idx = int(mode)
            if 0 <= idx < len(screens):
                return screens[idx]
        return prim

    def sync_monitor(self, force=False):
        scr = self.target_screen()
        if scr is None:
            return
        if force or scr is not getattr(self, "_monitor", None):
            self.on_primary(scr)

    def on_primary(self, scr):
        if scr is None:
            return
        previous = getattr(self, "_monitor", None)
        if previous is not None and previous is not scr:
            try:
                previous.geometryChanged.disconnect(self.place)
            except RuntimeError:  # Screen already removed.
                pass
        if previous is not scr:
            scr.geometryChanged.connect(self.place)
            self._monitor = scr
        self.place()

    def place(self):
        g = self._monitor.geometry()
        x = g.x() + (g.width() - WIN_W) // 2
        self._center_x = g.x() + g.width() / 2 - x
        self.setGeometry(x, g.y(), WIN_W, WIN_H)
        self.bg_gen += 1
        self.bg = None
        if self.isVisible():
            self.grab_bg()
            self.update()

    def capture_rect(self):
        # Windows keeps monitor origins in physical pixels. Scale only local offsets.
        g, k = self._monitor.geometry(), self.devicePixelRatioF()
        return (g.x() + round((self.x() - g.x()) * k), g.y() + round((self.y() - g.y()) * k),
                round(self.width() * k), round(self.height() * k))

    def showEvent(self, event):
        super().showEvent(event)
        # сами в свой снимок не попадаем — видно, что под нами (или, «видно в стримах», — не прячемся)
        self.apply_capture()
        self.grab_bg()
        if self.look["acrylic"]:
            self.bg_timer.start()
        self.update_hooks()

    def update_hooks(self):
        """Следить за окнами нужно только живому стеклу: остров виден и акрил включён; иначе — отписаться."""
        # и в «видно в стримах»: стекло там из окна под островом — сменилось окно, переснять
        want = self.isVisible() and bool(self.look.get("acrylic"))
        if want and not self.win_hooks:
            self.win_hooks = screen.watch_windows(self.on_window)
        elif not want and self.win_hooks:
            screen.unwatch_windows(self.win_hooks)
            self.win_hooks = []

    def hideEvent(self, event):
        super().hideEvent(event)
        self.bg_timer.stop()
        self.bg = None
        self.bg_gen += 1
        QTimer.singleShot(0, self.update_hooks)

    def enabled(self):
        return settings.get("enabled", True)

    def wanted_look(self):
        """Настройки стекла: как у виджетов (их раздел «app», меняется в каталоге) или свои (окно настроек)."""
        if settings.get("follow_widgets", True):
            app = widgets.section("app")
            src = {k: app.get(k, v) for k, v in LOOK_DEFAULT.items()}
        else:
            own = settings.get("look", {})
            if not isinstance(own, dict):
                own = {}
            src = {k: own.get(k, v) for k, v in LOOK_DEFAULT.items()}
        for key, low, high in (("blur", 0, 10), ("haze", skins.HAZE_MIN, 100), ("fill", 0, 100)):
            if type(src[key]) not in (int, float) or not low <= src[key] <= high:
                src[key] = LOOK_DEFAULT[key]
        # тема оформления — всегда общая с виджетами (вкладка «Темы» в каталоге)
        skin = widgets.section("app").get("skin", "liquid")
        src["skin"] = skin if isinstance(skin, str) and skin in skins.SKINS else "liquid"
        # своя тема: её цвета тоже в конфиге виджетов — поменяли в редакторе, остров перекрасится
        src["custom"] = skins.custom_spec(widgets.section("app").get("custom_skin"))
        # размер свечения встроенной темы («Неон») — ползунок на вкладке «Темы» в каталоге
        src["glow_size"] = skins.glow_size_of(widgets.section("app"), src["skin"])
        if src["skin"] != getattr(skins, "_current", None) or src["custom"] != getattr(skins, "_custom", None)                 or src["glow_size"] != getattr(skins, "_glow_size", None):
            skins.apply(src["skin"], src["custom"], src["glow_size"])  # тёмная ли своя тема — известно только после apply
        s = skins.SKINS[src["skin"]]
        # тема двигает стекло от настроек, а не заменяет их (как у виджетов: skins.glass_params)
        src["blur"], src["haze"] = skins.glass_params(src["blur"], src["haze"])
        if s["dark"] and src["theme"] not in ("light", "dark"):  # явный выбор светлого/тёмного — главнее темы
            src["theme"] = "dark"
        # «Видно в стримах» — свой тумблер острова (каталог → «Остров» → «Вид»), отдельно от виджетов: остров не
        # прячется от снимков — Discord и OBS его видят; снимать экран под собой тогда нельзя (снял бы сам себя) —
        # стекло из окна под островом (screen.under_small), размытие, замутнение и заливка работают как обычно
        # «Только пока открыт OBS» (настройка виджетов, общая): без OBS — обычное живое стекло
        src["shots"] = bool(settings.get("on_streams", True)) and (
            not widgets.section("app").get("streams_auto", False) or screen.streaming_app_running())
        return src

    def apply_capture(self):
        """Прятаться от снимков экрана (живое стекло) или быть видным (Discord, OBS) — по настройке."""
        if not self.isVisible():
            return
        if self.look.get("shots", True) or self.snap_timer.isActive():
            screen.include_in_capture(int(self.winId()))
        else:
            screen.exclude_from_capture(int(self.winId()))

    def warm_up(self):
        """Один раз нарисовать невидимо все шрифты острова: иначе первое раскрытие ждёт загрузки шрифтов (~25 мс —
        заметный рывок). Зовём при запуске и при смене размера текста."""
        img = QImage(64, 32, QImage.Format_ARGB32_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        sample = tr("АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЩЭЮЯабвгдежзиклмнопрстуфхцчшщыьэюя ABCxyz 0123456789:—·…%+")
        for size, fam in ((11, "Bahnschrift"), (12, "Segoe UI"), (13, "Segoe UI Semibold"), (15, "Segoe UI Semibold"),
                          (17, "Segoe UI Semibold"), (13, "Bahnschrift"), (13, "Bahnschrift SemiBold"),
                          (14, "Bahnschrift SemiBold"), (17, "Bahnschrift SemiBold"), (24, "Bahnschrift SemiBold"),
                          (26, "Bahnschrift SemiBold"), (34, "Bahnschrift SemiBold")):
            p.setFont(font(size, fam))
            p.drawText(0, 20, sample)
        p.end()

    def refresh_look(self, force=False):
        try:
            k = max(80, min(140, int(settings.get("font_scale", 100)))) / 100
        except (ValueError, TypeError, OverflowError):
            k = 1.0
        if k != FONT_K:  # размер текста поменяли в настройках
            set_font_scale(k)
            self.warm_up()
            force = True
            if self.view is not None:
                QTimer.singleShot(0, self.retarget)  # капсула под новый размер — плавно, пружиной
        look = self.wanted_look()
        dark = look["theme"] == "dark" if look["theme"] in ("dark", "light") else self.auto_dark
        if not force and look == self.look and dark == DARK:
            return
        acrylic_was = self.look.get("acrylic") if self.look else None
        shots_was = self.look.get("shots") if self.look else None
        if look["skin"] != self.look.get("skin") or look["custom"] != self.look.get("custom")                 or look["glow_size"] != self.look.get("glow_size"):
            skins.apply(look["skin"], look["custom"], look["glow_size"])
            # синий острова: у Liquid — свой, как был; у остальных тем — акцент темы
            BLUE.setRgb(*((0x4c, 0x8d, 0xff) if look["skin"] == "liquid" else skins.ACCENT.getRgb()[:3]))
        self.look = look
        set_palette(dark)
        self._chrome_key = None
        if look["acrylic"] != acrylic_was and self.isVisible():
            if look["acrylic"]:
                self.bg_timer.start()
                self.grab_bg()
            else:  # без акрила экран не снимаем вовсе — дешевле
                self.bg_timer.stop()
                self.bg = None
                self.bg_gen += 1
        elif look["acrylic"] and self.isVisible():
            self.grab_bg()  # новое размытие — сразу
        if look["shots"] != shots_was:
            self.apply_capture()
        self.update_hooks()
        self.repaint_area()

    def set_line(self, on):
        settings.set("line", bool(on))
        if not on:
            self.call_hidden = False  # из линии — и звонок снова капсулой
        self.hover = False
        self.peek_until = 0
        self.retarget()

    def set_enabled(self, on):
        settings.set("enabled", bool(on))
        self.poll()

    # ---------- стекло и скриншоты ----------

    def on_screenshot(self):
        self.shot_key_at = time.monotonic()
        if not self.look.get("shots", True):
            self.snap_timer.start()
            self.apply_capture()

    def grab_bg(self):
        look = self.look
        # размытие — как у виджетов: у них копия экрана меньше в 4 раза, у нас в 6 — радиус в 1.5 раза меньше
        radius = max(0, min(10, look["blur"])) * 2 / 3  # как в 0.4.4 (кривую 26.11 убрали: размытие было еле видно)
        haze, theme, prev = look["haze"], look["theme"], self.auto_dark
        if self.bg_busy:  # прошлый снимок ещё считается — снять сразу после него
            self.bg_again = True
            return
        if not self.isVisible() or not look.get("acrylic"):
            return
        self.bg_busy = True
        generation = self.bg_gen
        rect = self.capture_rect()

        def work():
            try:
                img = screen.frosted(*rect, radius=radius, haze=haze, theme=theme, prev_dark=prev)
            except Exception as _err:
                applog.error("island.grab_bg.work", _err)
                img = None
            try:
                self.bg_ready.emit((generation, look, img))
            except RuntimeError:
                pass
        POOL.submit(work)

    def on_window(self, hwnd, rect, foreground):
        """Окно открылось/закрылось/свернулось/сдвинулось над или под островом, или сменилось активное —
        стекло сразу переснимаем (а не ждём таймера), и ещё раз, когда анимация окна в Windows доиграет."""
        if not self.isVisible() or not self.look.get("acrylic"):
            return
        if not foreground and rect is not None:
            x0, y0, width, height = self.capture_rect()
            x1, y1 = x0 + width, y0 + height
            if rect[2] <= x0 or rect[0] >= x1 or rect[3] <= y0 or rect[1] >= y1:
                return  # окно не там, где остров
        self.bg_timer.setInterval(700)
        now = time.monotonic()
        if now - self.bg_kicked > 0.2:  # PrintWindow is expensive during a drag.
            self.bg_kicked = now
            self.grab_bg()
        self.bg_follow0.start()
        self.bg_follow1.start()  # анимация открытия/сворачивания в Windows ~0.25 с — снять и после неё
        self.bg_follow2.start()

    def on_bg(self, result):
        self.bg_busy = False
        generation, look, frame = result
        if self.bg_again:  # пока считали, под островом ещё что-то поменялось
            self.bg_again = False
            QTimer.singleShot(0, self.grab_bg)
        if generation != self.bg_gen or look != self.look or not self.look.get("acrylic"):
            return
        if frame is not None and self.isVisible():
            img, lum = frame
            # под островом то же самое — снимаем всё реже (до раза в 8 с: хуки окон всё равно будят мгновенно)
            same = self.bg is not None and img == self.bg
            self.bg_timer.setInterval(min(8000, self.bg_timer.interval() + 1000) if same else 900)
            if same:
                return
            self.bg = img
            # авто-тема: по яркости того, что под островом (между порогами — как была)
            self.bg_gen += 1
            self.bg_lum = lum
            self.auto_dark = lum < (TO_LIGHT if self.auto_dark else TO_DARK)
            if self.look.get("theme") == "auto" and self.auto_dark != DARK:
                self.refresh_look(force=True)
            self.repaint_area()

    # ---------- музыка ----------

    def on_media(self, state):
        music = state if state and "key" in state else None
        if music and music["key"] != self.cover_key:
            had = self.cover_key is not None
            self.cover_key = music["key"]
            img = music.get("cover")
            self.color = accent(img) if img is not None else None
            if had and music.get("playing"):  # сменился трек — показать какой, с волной
                self.mini_until = time.monotonic() + 3.5  # сменился трек — капсула чуть шире, с названием
                self.ripple(None, self.color)
        elif music and self.color is None and music.get("cover") is not None:  # обложка браузера приходит позже трека
            self.color = accent(music["cover"])
        if music and self.music and music.get("playing") != self.music.get("playing") and self.view \
                and self.view[0] == "music":
            self.ripple(None, self.color)
        if music and music.get("playing"):
            self.last_play = time.monotonic()
        self.music = music

    def music_pos(self):
        s = self.music
        pos = s["position"] + (time.monotonic() - s["read"] if s["playing"] else 0)
        return min(pos, s["duration"]) if s["duration"] else pos

    # ---------- Claude, таймер, помидор ----------

    def timer_state(self, now):
        c = timer_cfg()
        end = c.get("end")
        own = not widgets.widget_open("timer")  # виджета на столе нет — пищим и сбрасываем сами
        done = (end and now >= end) or ("left" in c and c["left"] == 0)
        if done:
            if self.done_seen is None:
                self.done_seen = now
                self.peek("timer", 8)
                self.ripple(None, RED)
                if own:
                    winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
            if own and end:
                widgets.patch("timer", {"end": None, "left": 0})
            if now - self.done_seen < 12:
                return "done"
            if own:
                widgets.patch("timer", {"left": None})
            return None
        self.done_seen = None
        if end:
            self.paused_at = None
            return "run"
        if c.get("left"):  # пауза: держим 2 минуты, потом прячем (таймер не сбрасываем)
            self.paused_at = self.paused_at or now
            return "pause" if now - self.paused_at < 120 else None
        self.paused_at = None
        return None

    def focus_state(self, now):
        c = focus_cfg()
        if c.get("end") and now >= c["end"] and not widgets.widget_open("focus"):  # виджета нет — переключаем сами
            if c["mode"] == "work":
                widgets.patch("focus", {"done": {"day": time.strftime("%Y-%m-%d"), "count": focus_today(c) + 1},
                                        "mode": "break", "end": now + focus_length(c, "break")})
            else:
                widgets.patch("focus", {"mode": "work", "end": None, "left": None})
            c = focus_cfg()
        state = c["mode"] if c.get("end") else "pause" if c.get("left") else None
        prev, self.focus_prev = self.focus_prev, state
        if prev == "work" and state == "break":  # помидор готов — перерыв
            self.peek("focus", 5)
            self.ripple(None, GREEN)
            winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
        elif prev == "break" and state is None:  # перерыв кончился — показать и минуту ждать нажатия
            self.peek("focus", 5)
            self.ripple(None, TOMATO)
            winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
            self.focus_ready_until = now + 60
        if state == "pause":  # пауза: держим 2 минуты
            self.focus_paused_at = self.focus_paused_at or now
            return state if now - self.focus_paused_at < 120 else None
        self.focus_paused_at = None
        if state is None and now < self.focus_ready_until:
            return "ready"
        return state

    # ---------- короткие сообщения ----------

    def show_toast(self, kind, seconds, **data):
        self.toast = {"kind": kind, "until": time.monotonic() + seconds, **data}
        self.poll()

    def check_audio(self):
        vol = self.audio.read()
        now = time.monotonic()
        if now - self.audio_checked > 5:  # подключили наушники / сменили устройство (дорого — раз в 5 с)
            self.audio_checked = now
            name = self.audio.name
            self.audio.refresh()
            if self.audio.name and name and self.audio.name != name:
                self.vol = self.audio.read()
                self.show_toast("device", 2.5, name=self.audio.name)
                return
            vol = self.audio.read()
        if vol is not None and self.vol is not None and vol != self.vol:
            self.vol = vol
            self.show_toast("volume", 1.8)
        self.vol = vol

    def check_weather(self):
        """«Через 40 мин дождь» / «Дождь закончится к 16:00» — из виджета «Погода», каждое — один раз."""
        alert = widgets.weather_alert()
        if alert and alert["key"] != self.weather_key:
            self.weather_key = alert["key"]
            if time.monotonic() - self.started > 5:  # не при запуске острова: это было бы старое
                self.show_toast("weather", 5, precip=alert.get("kind"),
                                **{k: alert.get(k) for k in ("event", "at", "minutes", "temp")})

    def check_caps(self):
        caps = screen.caps_lock()
        if caps != self.caps:
            self.caps = caps
            self.show_toast("caps", 1.5)

    def check_layout(self):
        """Сменили раскладку в том же окне (Alt+Shift, Win+Пробел) — «RU · Русский». Переключились на окно
        с другой раскладкой — это не смена, молчим."""
        hwnd, lid = sense.layout()
        old_hwnd, old_lid = self.layout_prev
        self.layout_prev = (hwnd, lid)
        if hwnd and hwnd == old_hwnd and lid and old_lid and lid != old_lid and settings.get("layout_toast", True):
            code, name = sense.layout_names(lid)
            self.show_toast("layout", 1.4, code=code, name=name)

    def check_hoversage(self):
        """Live Hoversage summary + one-shot low-quota / rate-limit alert toast (opt-in)."""
        want_drop = bool(settings.get("hoversage_drop", False))
        want_alert = bool(settings.get("quota_alerts", False))
        if not want_drop and not want_alert:
            self.hs_summary = None
            return
        summary = widgets.hoversage_summary()
        self.hs_summary = summary
        if not summary:
            return
        if not self.hs_seeded:
            self.hs_seeded = True
            self.hs_alerts_seen.update(a["fp"] for a in summary.get("alerts") or ())
            return
        if not want_alert or self.full_screen():
            self.hs_alerts_seen.update(a["fp"] for a in summary.get("alerts") or ())
            return
        for alert in summary.get("alerts") or ():
            if alert["fp"] in self.hs_alerts_seen:
                continue
            self.hs_alerts_seen.add(alert["fp"])
            if len(self.hs_alerts_seen) > 128:
                self.hs_alerts_seen = {a["fp"] for a in summary.get("alerts") or ()}
            self.show_toast("quota", 5.5, **alert)
            urgent = alert.get("status") == "rate_limited" or alert.get("used", 0) >= 95.0
            self.ripple(None, RED if urgent else ORANGE)
            break

    def check_brightness(self):
        """Laptop internal panel brightness HUD toast (0.15ms Win32 \\\\.\\LCD IOCTL)."""
        val = sense.display_brightness()
        if val is None:
            self.brightness_val = None
            return
        prev = self.brightness_val
        self.brightness_val = val
        if prev is not None and val != prev and settings.get("brightness_toast", True) and not self.full_screen():
            self.show_toast("brightness", 1.8, level=val)

    def check_power(self):
        """Laptop battery / charger liquid-glass toast (plugged in, unplugged, 20% & 10% alerts)."""
        now = time.monotonic()
        if now - self.power_checked < 1.0:
            return
        self.power_checked = now
        st = sense.power_status()
        if st is None:
            self.power_prev = None
            return
        prev = self.power_prev
        self.power_prev = st
        if prev is None:
            if not st["plugged"]:
                if st["percent"] <= 20:
                    self.power_warned.add(20)
                if st["percent"] <= 10:
                    self.power_warned.add(10)
            return
        if st["plugged"]:
            self.power_warned.clear()
        if not settings.get("battery_toast", True) or self.full_screen():
            return
        if st["plugged"] != prev["plugged"]:
            kind = "plugged" if st["plugged"] else "unplugged"
            self.show_toast("battery", 3.2, state=kind, percent=st["percent"],
                            charging=st["charging"], life_secs=st["life_secs"])
            self.ripple(None, GREEN if st["plugged"] else (ORANGE if st["percent"] <= 20 else BLUE))
            return
        if not st["plugged"]:
            for thresh, color in ((10, RED), (20, ORANGE)):
                if st["percent"] <= thresh and thresh not in self.power_warned:
                    self.power_warned.add(thresh)
                    self.show_toast("battery", 4.5, state="low", percent=st["percent"],
                                    charging=False, life_secs=st["life_secs"])
                    self.ripple(None, color)
                    break

    def check_notes(self):
        """Пришло уведомление (Telegram, Discord…) — капсула раскрывается: аватар, от кого, первая строка."""
        notes = self.sense.notes
        if not notes:
            return
        if not settings.get("notifications", True) or self.full_screen():
            notes.clear()
            return
        if self.toast and self.toast["kind"] in ("shot", "notif") and time.monotonic() < self.toast["until"] - 3.5:
            return  # прошлое ещё читают — следующее подождёт пару секунд
        n = notes.pop(0)
        img = QImage(n["image"]) if n.get("image") else None
        if img is not None and img.isNull():
            img = None
        if img is not None:
            img = img.scaled(96, 96, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self.show_toast("notif", 5, app=n["app"], color=n["color"], link=n.get("open"), title=n["title"],
                        text=n["text"], avatar=img)
        self.ripple(None, QColor(n["color"]))

    def call_state(self):
        st = self.sense.state
        call = st.get("call") if settings.get("calls", True) else None
        if call and time.time() - call["since"] < 1.5:  # только что сняли трубку — без мигания от коротких щелчков
            call = None
        return call

    def open_shot(self):
        t = self.toast or {}
        img = t.get("img")
        if img is None:
            return
        import tempfile
        path = os.path.join(tempfile.gettempdir(), "island_screenshot.png")
        if img.save(path, "PNG"):
            os.startfile(path)

    def on_clip(self):
        if time.monotonic() - self.started < 3:
            return
        cb = QApplication.clipboard()
        md = cb.mimeData()
        if md is None:
            return
        # менеджеры паролей помечают буфер «не показывать» — тогда без текста
        secret = any("ExcludeClipboardContentFromMonitorProcessing" in f or "CanIncludeInClipboardHistory" in f
                     for f in md.formats())
        if md.hasImage():
            img = cb.image()
            if img.isNull():
                return
            if self.clip_same(("img", img.size().toTuple(), bytes(img.scaled(16, 16).constBits()))):
                return
            if time.monotonic() - self.shot_key_at < 90:  # жали PrtSc / Win+Shift+S — это снимок
                self.shot_key_at = -1e9
                self.show_toast("shot", 5, img=img, size=(img.width(), img.height()),
                                thumb=img.scaled(240, 144, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                return
            self.show_toast("clip", 2.4, text=tr("Картинка"),
                            thumb=img.scaled(96, 96, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        elif md.hasText():
            text = " ".join(md.text().split())
            if text and not self.clip_same(("text", text)):
                self.show_toast("clip", 2.0, text="" if secret else text, thumb=None)

    def clip_same(self, sig):
        """В буфере то же, что уже показали? Программа при закрытии своего окна кладёт в буфер скопированное
        ещё раз (отдаёт данные насовсем) — буфер «меняется», а нового ничего нет: «скопировано» не показываем."""
        same = sig == getattr(self, "clip_sig", None)
        self.clip_sig = sig
        return same

    def wheelEvent(self, event):
        """Колесо над островом — громкость."""
        if not self.over_island(event.position()):
            event.ignore()
            return
        steps = event.angleDelta().y() / 120
        if steps:
            self.audio.change(0.02 * steps)
            self.vol = self.audio.read()
            self.show_toast("volume", 1.8)

    # ---------- что показывать ----------

    def newyear_state(self):
        """("count", секунд до полуночи) в последнюю минуту года, ("party", секунд после) первые 25 с нового —
        иначе (None, 0). Время — местное, как у часов Windows."""
        from datetime import datetime, timedelta
        now = datetime.now() + timedelta(seconds=NY_SHIFT)
        if now.month == 12 and now.day == 31:
            left = (datetime(now.year + 1, 1, 1) - now).total_seconds()
            if left <= 60:
                return "count", left
        elif now.month == 1 and now.day == 1:
            since = (now - datetime(now.year, 1, 1)).total_seconds()
            if since < 25:
                return "party", since
        return None, 0.0

    def ny_year(self):
        from datetime import datetime, timedelta
        now = datetime.now() + timedelta(seconds=NY_SHIFT)
        return now.year + 1 if now.month == 12 else now.year

    def peek(self, kind, seconds):
        self.peek_kind, self.peek_until = kind, time.monotonic() + seconds

    def full_screen(self):
        """Игра или видео на весь экран острова — острова не видно."""
        monitor = screen.fullscreen_monitor()
        if monitor is None:
            return False
        scr = getattr(self, "_monitor", None) or QApplication.primaryScreen()
        if scr is None:
            return False
        g = scr.geometry()
        return monitor[:2] == (g.x(), g.y())

    def wanted_lang(self):
        """Язык острова: свой (настройки острова) или как у виджетов."""
        return lang.choose_language(settings.get("lang"), widgets.section("app").get("lang"))

    def restart(self):
        """Язык читается при запуске (подписи меню собираются тогда же) — сменили язык: перезапуск."""
        QProcess.startDetached(sys.executable, [os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py"),
                                                "--restart"])
        QApplication.quit()

    def poll(self):
        now = time.time()
        settings.reload_if_changed()  # настройки меняют и в окне виджетов (раздел «Остров») — подхватить сразу
        keys = settings.get("hotkey", "ctrl+alt+i")
        if keys != self.hotkey:  # сочетание сменили в настройках — назначить сразу, без перезапуска
            self.hotkey = keys
            self.hotkey_ok = screen.register_hotkey(int(self.winId()), HOTKEY_ID, keys)
        if now - getattr(self, "tz_checked", 0) > 30:  # пояс или время системы могли поменять
            self.tz_checked = now
            screen.refresh_timezone()
        if self.wanted_lang() != lang.LANG:  # язык виджетов поменяли, а остров «как у виджетов»
            self.restart()
            return
        self.sync_monitor()
        self.refresh_look()
        self.check_audio()
        self.check_caps()
        self.check_weather()
        self.check_layout()
        self.check_notes()
        self.check_hoversage()
        self.check_power()
        self.check_brightness()
        if self.toast and self.toast["kind"] in ("shot", "notif") and self.hover:  # читают — не убирать
            self.toast["until"] = max(self.toast["until"], time.monotonic() + 1.0)
        if self.toast and time.monotonic() >= self.toast["until"]:
            self.toast = None
        call = self.call_state()
        if call and not self.call_prev:  # звонок начался — показать крупно на 4 с
            self.peek("call", 4)
            self.ripple(None, QColor(call["color"]))
        self.call_prev = call
        priv = self.sense.state if settings.get("privacy", True) else {}
        self.agent = self.agents.pick(now) if settings.get("agents", True) else (None, None, {})
        who, cs = self.agent[0], self.agent[1]
        if (who, cs) != self.agent_prev and cs in ("ask", "done"):  # спрашивает или закончил — раскрыться
            self.peek("agent", 6 if cs == "ask" else 4)
            self.ripple(None, YELLOW if cs == "ask" else GREEN)
        self.agent_prev = (who, cs)
        ts = self.timer_state(now)
        fs = self.focus_state(now)
        items = []
        ny, ny_t = self.newyear_state() if settings.get("newyear", True) else (None, 0.0)
        self.ny = (ny, ny_t)
        if ny:
            items.append((-0.5, "newyear", ny))
            stage = "party" if ny == "party" else ("ten" if ny_t <= 10.5 else "count")
            if stage != getattr(self, "ny_prev", None):
                if stage == "ten":  # последние 10 секунд — крупно
                    self.peek("newyear", ny_t + 0.6)
                elif stage == "party":  # полночь — салют
                    self.peek("newyear", 15)
                    self.ripple(None, GOLD)
            self.ny_prev = stage
        else:
            self.ny_prev = None
        if self.toast:
            items.append((-1, "toast", self.toast["kind"]))
        if ts == "done":
            items.append((0, "timer", ts))
        if cs == "ask":
            items.append((1, "agent", cs))
        if cs == "done":
            items.append((2, "agent", cs))
        if fs == "ready":
            items.append((2.5, "focus", fs))
        if call:  # долгий звонок не занимает центр: при другом деле он — пилюля справа (клик — в центр)
            items.append((4.5, "call", "on"))
        if ts == "run":
            items.append((3, "timer", ts))
        if fs in ("work", "break"):
            items.append((3.5, "focus", fs))
        m = self.music
        if m and m.get("playing"):
            items.append((4, "music", "play"))
        if cs and cs not in ("ask", "done"):
            items.append((5, "agent", cs))
        if ts == "pause":
            items.append((6, "timer", ts))
        if fs == "pause":
            items.append((6.5, "focus", fs))
        # на паузе музыка не пропадает (пользователь: «вырубил песню — чтобы не пропадала»): остаётся, пока плеер
        # открыт; закрыли плеер (Spotify, вкладку YouTube Music) — уходит сама
        if m and not m.get("playing"):
            items.append((7, "music", "pause"))
        if settings.get("hoversage_drop", False) and self.hs_summary and self.hs_summary.get("live_count", 0) > 0:
            items.append((7.8, "hoversage", "on"))
        if not call and (priv.get("mic") or priv.get("cam")):
            items.append((8, "privacy", "cam" if priv.get("cam") else "mic"))
        # погода — маленькая пилюля слева от капсулы (сводку пишет виджет «Погода»);
        # клик по ней раскрывает карточку погоды на время подсмотра
        self.wx = widgets.weather_now() if settings.get("weather_idle", True) else None
        if self.wx and self.peek_kind == "weather" and time.monotonic() < self.peek_until:
            items.append((9.5, "weather", "on"))
        # «Всегда показывать»: время — в центре острова, остров не исчезает; музыка, таймер, помощник и прочее —
        # каплями справа (клик — в центр). Срочное (всплывашка, дозвеневший таймер, вопрос или «готово» помощника,
        # конец перерыва) всё равно встаёт в центр само
        if settings.get("always", True):
            items.append((2.9, "clock", "on"))
        if not self.enabled() or self.full_screen():
            items = []
        self.items = [(k, s) for _, k, s in sorted(items)]
        # Adaptive poll interval: 500ms when completely settled & static, 250ms whenever active/hovered.
        active = bool(self.hover or self.toast or self.peek_until > time.monotonic() or call
                      or (m and m.get("playing")) or ts == "run" or fs in ("work", "break")
                      or cs or ny or self.vsync.running)
        want_poll = 250 if active else 500
        if self.poller.interval() != want_poll:
            self.poller.setInterval(want_poll)
        self.retarget()

    def state_of(self, kind):
        for k, s in self.items:
            if k == kind:
                return s
        return None

    def primary(self):
        # всплывашку уже убрали (клик, истекла), а список дел пересчитается только на опросе — её не считаем
        kinds = [k for k, _ in self.items if k != "toast" or self.toast is not None]
        if not kinds:
            self.third = None
            return None, None
        if kinds[0] == "toast":
            first = "toast"
        elif self.peek_kind in kinds and time.monotonic() < self.peek_until:
            first = self.peek_kind
        elif self.pinned in kinds:
            first = self.pinned
        else:
            first = kinds[0]
        rest = [k for k in kinds if k not in (first, "toast")]
        self.third = rest[1] if len(rest) > 1 else None  # вторая капля справа
        return first, (rest[0] if rest else None)

    def expanded(self):
        return self.hover or time.monotonic() < self.peek_until

    def calling(self):
        """Дело зовёт (Claude спрашивает, таймер дозвенел, перерыв кончился) — свечение дышит."""
        return self.state_of("agent") == "ask" or self.state_of("timer") == "done" \
            or self.state_of("focus") == "ready"

    def line_mode(self, first):
        """Свёрнуть в линию сейчас? Включено в настройках, мышь не над островом, и нет ничего важного:
        всплывашки, звонка, вопроса помощника, дозвеневшего таймера."""
        # звонок сам в линию не прячется — но если его смахнули вверх (call_hidden), прячется до конца звонка
        # время («Всегда показывать») — тоже: смахнул вверх — линия, клик по линии — время снова
        return bool(settings.get("line", False)) and not self.expanded() and first not in ("toast", "newyear") \
            and (first != "call" or getattr(self, "call_hidden", False)) and not self.calling()

    def draw_line(self, p, r, big):
        """У линии содержимого нет — только сама полоска (её рисует paintEvent)."""

    def view_size(self, view):
        """Размер капсулы под вид; крупнее текст — шире капсула (высота свёрнутой та же)."""
        if view[0] == "line":
            return LINE_W, LINE_H
        if view[0] == "toast":
            k = self.toast["kind"] if self.toast else view[1]
            w, h = TOASTS.get(k, 240), TOAST_H.get(k, H)
        else:
            w, h = SIZES[view]
        if view == ("music", False):  # там только обложка и эквалайзер
            return w, h
        grow = (FONT_K - 1) * (0.5 if h > H else 0.9)
        return round(w * (1 + grow)), h

    def retarget(self):
        first, second = self.primary()
        if self.state_of("call") is None:
            self.call_hidden = False  # звонок кончился — следующий снова покажется капсулой
        if first is None:
            view = None
            self.alpha.set(0)
            self.w.set(H)
            self.h.set(H)
            self.want_bubble = False
            self.want_bubble2 = False
            self.want_wpill = False
            self.place_bubble()
            self.glow.set(0)
        else:
            if not self.isVisible():
                self.w.jump(H * 0.6)
                self.h.jump(H * 0.6)
                self.alpha.jump(0)
                self.show()
            if self.line_mode(first):
                view = ("line", False)
            elif first == "toast":
                view = ("toast", self.toast["kind"])
            elif first == "music" and not self.expanded() and time.monotonic() < self.mini_until:
                view = ("music", "mini")
            else:
                view = (first, self.expanded())
            tw, th = self.view_size(view)
            # как жидкость: раскрываясь, сперва тянется вширь, потом вниз; сворачиваясь — наоборот
            if view[0] == "line" or (self.view and self.view[0] == "line"):
                # в линию и из линии — ширина и высота вместе: иначе по пути получалась широкая плоская плашка
                self.w.k, self.h.k = 300, 300
            elif th > self.h.target:
                self.w.k, self.h.k = 340, 220
            elif th < self.h.target:
                self.w.k, self.h.k = 230, 320
            self.w.set(tw)
            self.h.set(th)
            self.alpha.set(1)
            self.want_bubble = bool(second) and th <= H and view[0] != "line"
            # звонок справа — пилюлей с временем; время — пилюлей под цифры
            third = self.third
            self.want_bubble2 = bool(third) and self.want_bubble
            for kind, visible, spring, width in (
                (second, self.want_bubble, self.bubble, self.bub_w),
                (third, self.want_bubble2, self.bubble2, self.bub2_w),
            ):
                if visible:
                    target = {"call": CALL_PILL_W, "clock": CLOCK_PILL_W}.get(kind, H)
                    if spring.x <= 0:
                        width.jump(target)
                    else:
                        width.set(target)
            st = getattr(getattr(self, "sense", None), "state", None) or {}
            mic_dot = (settings.get("privacy", True) and bool(st.get("mic") or st.get("cam"))
                       and first != "call" and second not in ("call", "privacy"))  # точка слева — только когда её видно
            self.want_wpill = bool(getattr(self, "wx", None)) and first != "weather" and th <= H and not mic_dot \
                and view[0] != "line"
            right = (self.bub_w.target + GAP if self.want_bubble else 0) + (
                self.bub2_w.target + GAP if self.want_bubble2 else 0)
            fits = tw + WPILL_W + GAP + right <= min(WIN_W, self._monitor.geometry().width()) - 24
            if self.want_wpill and not fits:  # всё равно не влезает — погоду спрятать,
                self.want_wpill = False                                     # а не обрезать краем окна
            self.place_bubble()
            self.glow.set(1 if (view[1] is True) or self.calling() else 0)
        if view != self.view:
            if view is not None and self.view is not None:
                self.old_view = self.view if self.fade > 0.5 else self.old_view
                self.fade = 0.0
            elif view is not None:
                self.old_view, self.fade = None, 0.0
            self.view = view
        if first is not None or self.isVisible():
            moving_now = any(s.x != s.target for s in self.springs()) or self.fade < 1
            if moving_now:
                self.go_vsync()  # пошло движение — сразу кадр в кадр с монитором
                self._paint_sig = None
                self.repaint_area()
            else:
                kind = self.view[0] if self.view else None
                need_anim = bool(
                    self.ripples or self.swap is not None or self.peek_until or self.mini_until
                    or self.calling() or self.comet.moving()
                    or (kind == "music" and self.music and self.music.get("playing"))
                    or (kind == "clock" and self.view[1])
                    or kind in ("timer", "focus", "newyear", "call", "agent")
                    or self.primary()[1] in ("call", "agent") or self.third == "agent"
                )
                if need_anim and not self.anim.isActive() and not self.vsync.running:
                    self.last_step = time.monotonic()
                    self.anim.start()
                # Only repaint when visible content actually changed (avoid 4x/sec idle repaints on static clock!)
                t_key = int(time.time() // 60) if (self.view == ("clock", False) and not need_anim) else int(time.time() * 4)
                sig = (self.view, tuple(self.items), self.want_bubble, self.want_bubble2, self.want_wpill,
                       id(self.wx), id(self.hs_summary), id(self.toast), self.hover, t_key)
                if sig != getattr(self, "_paint_sig", None):
                    self._paint_sig = sig
                    self.repaint_area()

    def springs(self):
        return self.w, self.h, self.bubble, self.bubble2, self.bub_w, self.bub2_w, self.wbub, self.alpha, self.glow

    def go_vsync(self):
        """Движение: такт — сам монитор (DwmFlush), а не таймер: кадры не двоятся и не теряются."""
        if not self.vsync.running:
            self.anim.stop()
            self.last_step = time.monotonic()
            self.vsync.start()

    def start_swap(self, rect, kind):
        """Клик по капле: она летит в центр и вливается в капсулу; капли справа (и погода, если летит она)
        прячутся и выдавливаются из капсулы заново, когда капля долетит."""
        if rect.isEmpty() or not kind:
            return
        # Keep the launch offset relative to the pill while the assembly recenters.
        self._launch_offset = rect.center().x() - self.shapes()[0].center().x()
        self.swap = (time.monotonic(), QRectF(rect), kind)
        if kind == "weather":
            self.wbub.jump(0)
        elif rect == self.bubble2_rect:
            self.bubble2.jump(0)
        elif self.bubble2.x <= 0:
            self.bubble.jump(0)
        for spring in (self.bubble, self.bubble2):
            spring.k, spring.zeta = 900, 1.0
            spring.set(0)
        self.go_vsync()

    def swap_progress(self):
        """0..1 — сколько пролетела капля; нет перелёта — 1."""
        if not self.swap:
            return 1.0
        u = (time.monotonic() - self.swap[0]) / SWAP_T
        if u >= 1:
            self.swap = None
            return 1.0
        return u

    def place_bubble(self):
        """Капля второго дела выходит только из уже свёрнутой капсулы (иначе прилипает к углу большой карточки),
        а при раскрытии прячется быстро — раньше, чем карточка вырастет."""
        # летит в центр — капли справа ждут (выйдут, когда она вольётся); погода ждёт, только если летит она сама
        flying = self.swap_progress() < 0.6
        weather_flying = flying and self.swap and self.swap[2] == "weather"
        if self.want_bubble:
            if not flying and self.h.x <= H + 3 and self.bubble.target != 1:
                self.bubble.k, self.bubble.zeta = 220, 0.72  # выходит мягко, с перелётом — «отрывается»
                self.bubble.set(1)
        elif self.bubble.target != 0:
            self.bubble.k, self.bubble.zeta = 900, 1.0  # прячется быстро и без перелёта
            self.bubble.set(0)
        # вторая капля справа — следом за первой
        if self.want_bubble2:
            if not flying and self.h.x <= H + 3 and self.bubble2.target != 1 and self.bubble.x > 0.5:
                self.bubble2.k, self.bubble2.zeta = 220, 0.72
                self.bubble2.set(1)
        elif self.bubble2.target != 0:
            self.bubble2.k, self.bubble2.zeta = 900, 1.0
            self.bubble2.set(0)
        # пилюля погоды слева — так же: выходит из свёрнутой капсулы, прячется до раскрытия
        if self.want_wpill:
            if not weather_flying and self.h.x <= H + 3 and self.wbub.target != 1:
                self.wbub.k, self.wbub.zeta = 220, 0.72
                self.wbub.set(1)
        elif self.wbub.target != 0:
            self.wbub.k, self.wbub.zeta = 900, 1.0
            self.wbub.set(0)

    def open_weather_pill(self, pos=None):
        """Раскрыть карточку погоды из пилюли (клик по ней; служебная команда «peek weather» — без клика)."""
        if not self.wx or self.wpill_rect.isEmpty():
            return
        self.start_swap(self.wpill_rect, "weather")
        self.peek("weather", 8)
        self.poll()
        self.ripple(pos if pos is not None else self.wpill_rect.center(), self.kind_color("weather"))

    def repaint_area(self):
        """Перерисовать только место вокруг капсулы (со свечением) и где она была в прошлый раз:
        окно 520×200 целиком Windows перекладывает заметно дороже."""
        # слева — точка микрофона; у темы с ореолом («Неон») — запас на ореол со всех сторон: иначе пиксели
        # свечения за краем области не стирались, и каждый кадр анимации оставлял след (полосы под островом)
        if skins.glow_colors() is not None:
            # с ореолом — окно целиком: частичная перерисовка оставляла от ореола полосы-следы над столом,
            # когда капсула сжималась (особенно в линию, где ореола уже нет)
            self._painted = None
            self.update()
            return
        area = self.shapes()[2].boundingRect().adjusted(-24, -10, 18, 22).toAlignedRect()
        last = getattr(self, "_painted", None)
        self._painted = area
        self.update(area.united(last) if last is not None else area)

    def ripple(self, center, color):
        """Волна от точки (None — от середины капсулы), гаснет сама."""
        self.ripples.append((center, time.monotonic(), QColor(color) if color is not None else QColor(FG)))
        self.flash = 1.0
        if self.isVisible():
            self.retarget()

    def on_vsync(self):
        self.vsync.pending = False
        self.step()

    def step(self):
        now = time.monotonic()
        dt = min(1 / 30, now - self.last_step)
        self.last_step = now
        moving = False
        for s in self.springs():
            moving = s.step(dt) or moving
        if self.fade < 1:
            self.fade = min(1.0, self.fade + dt / 0.32)
            moving = True
        self.flash = 0.0  # вспышки (свечения) больше нет
        self.ripples = [r for r in self.ripples if now - r[1] < 0.8]
        moving = moving or bool(self.ripples)
        if self.swap is not None:
            moving = True
            if self.swap_progress() >= 0.6:
                self.place_bubble()
        if self.peek_until and now >= self.peek_until:  # подсмотр кончился — свернуть
            self.peek_until = 0
            self.peek_kind = None
            self.retarget()
        if (self.want_bubble and self.bubble.target == 0) or (self.want_wpill and self.wbub.target == 0) \
                or (self.want_bubble2 and self.bubble2.target == 0):
            self.place_bubble()  # карточка свернулась — теперь капле можно выйти
            moving = moving or self.bubble.x != self.bubble.target or self.wbub.x != self.wbub.target \
                or self.bubble2.x != self.bubble2.target
        if self.mini_until and now >= self.mini_until:  # подсказка о треке — обратно в капсулу
            self.mini_until = 0
            self.retarget()
        if self.view is None and self.alpha.x <= 0.01 and not moving:
            self.anim.stop()
            self.vsync.stop()
            self.hide()
            return
        # двигается — кадр в кадр с монитором; зовёт или раскрытая музыка (бегущий свет) — 30 к/с;
        # эквалайзер — 15; персонаж — со скоростью своих кадров; иначе хватает 4 (секунды таймера)
        kind = self.view[0] if self.view else None
        playing = kind == "music" and self.music and self.music.get("playing")
        if moving:
            self.go_vsync()
            self.repaint_area()
            return
        self.vsync.stop()  # встало на место — дальше редкий таймер (или стоп на статике)
        if self.calling() or (playing and self.view[1]) or (kind == "newyear" and self.view[1]) \
                or self.comet.moving():
            interval = 33  # салют и отсчёт крупно — плавно
        elif playing:
            interval = 66
        elif kind == "agent" or "agent" in self.primary()[1:2] or self.third == "agent":
            interval = min(250, ag.speed(self.agent[0], self.state_of("agent")))
        elif kind == "call" or self.primary()[1] == "call":
            interval = 50  # полоски голоса
        elif kind == "clock" and self.view[1]:
            interval = 500  # expanded clock with live seconds
        elif kind in ("timer", "focus", "newyear") or self.peek_until or self.mini_until:
            interval = 250
        else:
            # Static collapsed clock, weather, hoversage, line, or paused media — zero idle timer wakeups!
            self.anim.stop()
            return
        if self.anim.interval() != interval:
            self.anim.setInterval(interval)
        if not self.anim.isActive():
            self.anim.start()
        self.repaint_area()

    # ---------- форма ----------

    def shapes(self):
        """Капсула, капля второго дела и общий контур (с перемычкой, пока капля рядом)."""
        w, h, b, wb = self.w.x, self.h.x, max(0.0, self.bubble.x), max(0.0, self.wbub.x)
        bw = self.bub_w.x
        b2, bw2 = max(0.0, self.bubble2.x), self.bub2_w.x
        if h < H * 0.95:  # капсула ещё (или уже) тоньше обычной — из линии / в линию: капли не торчат из полоски
            f = max(0.0, min(1.0, (h - H * 0.7) / (H * 0.25))) ** 2
            b, wb, b2 = b * f, wb * f, b2 * f
        u = self.swap_progress()
        fly = (self.swap[1], u, self.swap[2]) if self.swap else None
        key = (round(w, 2), round(h, 2), round(b, 3), round(wb, 3), bw, round(b2, 3), bw2, round(u, 3),
               self._center_x, self.swap[0] if self.swap else None)
        if getattr(self, "_shape_key", None) == key:  # стоит на месте — тот же контур, не пересчитываем
            return self._shape
        self._shape_key = key
        self._shape = self._shapes(w, h, b, wb, bw, b2, bw2, fly)
        return self._shape

    @staticmethod
    def _neck(x1, x2, d, gap):
        """Перемычка между капсулой (край x1) и каплей (край x2, высота d): пока близко — тянется, как жидкость."""
        radius = min(H, d) / 2
        neck = radius * max(0.0, 1 - gap / 7.0) * 0.75
        if neck <= 0.6:
            return None
        cy = TOP + H / 2
        mid = (x1 + x2) / 2
        bridge = QPainterPath(QPointF(x1, cy - radius * 0.86))
        bridge.quadTo(QPointF(mid, cy - neck), QPointF(x2, cy - d / 2 * 0.86))
        bridge.lineTo(QPointF(x2, cy + d / 2 * 0.86))
        bridge.quadTo(QPointF(mid, cy + neck), QPointF(x1, cy + radius * 0.86))
        bridge.closeSubpath()
        return bridge

    def _shapes(self, w, h, b, wb=0.0, bw=H, b2=0.0, bw2=H, fly=None):
        """-> капсула, капля справа (второе дело), общий контур, пилюля погоды слева, вторая капля справа."""
        # Grow from zero and retract continuously as an expanded card takes over.
        taper = max(0.0, min(1.0, 1 - (h - H) / H))
        b, wb, b2 = (min(1.0, max(0.0, k)) * taper for k in (b, wb, b2))
        d, dw, gap = H * b, bw * b, GAP * b
        wd, wh, wgap = WPILL_W * wb, H * wb, GAP * wb
        d2, dw2, gap2 = H * b2, bw2 * b2, GAP * b2
        center = getattr(self, "_center_x", WIN_W / 2)
        left = center - (w + gap + dw + gap2 + dw2 - wgap - wd) / 2
        # линия поднимается к краю экрана (тем выше, чем тоньше остров — переход в капсулу плавный)
        lift = max(0.0, min(1.0, (H * 0.6 - h) / (H * 0.6 - LINE_H))) * (TOP - LINE_TOP)
        pill = QRectF(left, TOP - lift, w, h)
        bub = QRectF(pill.right() + gap, TOP + (H - d) / 2, dw, d) if d else QRectF()
        wp = QRectF(pill.left() - wgap - wd, TOP + (H - wh) / 2, wd, wh) if wd else QRectF()
        bub2 = QRectF(pill.right() + gap + dw + gap2, TOP + (H - d2) / 2, dw2, d2) if d2 else QRectF()
        path = QPainterPath()
        radius = min(h / 2, 30)
        path.addRoundedRect(pill, radius, radius)
        if d:
            drop = QPainterPath()
            drop.addRoundedRect(bub, d / 2, d / 2)
            path = path.united(drop)
            bridge = self._neck(pill.right() - 8, bub.left() + min(6, dw / 2), d, gap)
            if bridge is not None:
                path = path.united(bridge)
        if wd:
            drop = QPainterPath()
            drop.addRoundedRect(wp, wh / 2, wh / 2)
            path = path.united(drop)
            bridge = self._neck(pill.left() + 8, wp.right() - min(6, wd / 2), wh, wgap)
            if bridge is not None:
                path = path.united(bridge)
        if d2:  # вторая капля справа — с перемычкой к первой
            drop = QPainterPath()
            drop.addRoundedRect(bub2, d2 / 2, d2 / 2)
            path = path.united(drop)
            bridge = self._neck(bub.right() - min(8, dw / 2), bub2.left() + min(6, dw2 / 2),
                                min(d, d2), gap2)
            if bridge is not None:
                path = path.united(bridge)
        blob = QRectF()
        if fly:  # капля летит в центр: по дуге «вглубь» капсулы, в полёте чуть вытягивается, у цели — сливается
            src, u, kind = fly
            e = ease(u)
            stretch = 1 + 0.22 * math.sin(math.pi * min(1.0, u * 1.2))
            # растёт до размера капсулы, но не до раскрытой карточки: летит она в карточку погоды — капля,
            # почти с карточку размером, но ещё слева от центра, выпирала за её левый край и съезжала обратно
            card = kind == "weather" or pill.height() > H + 4  # пилюля погоды раскрывается в карточку
            tw = min(pill.width(), max(src.width() * 1.6, 2 * H)) if card else pill.width()
            th = min(pill.height(), H) if card else pill.height()
            bw_, bh_ = src.width() + (tw - src.width()) * e, src.height() + (th - src.height()) * e
            bw_ = min(bw_ * stretch, max(bw_, tw))
            offset = getattr(self, "_launch_offset", src.center().x() - center)
            cx = pill.center().x() + offset * (1 - e)
            cy = src.center().y() + (pill.top() + th / 2 - src.center().y()) * e
            blob = QRectF(cx - bw_ / 2, cy - bh_ / 2, bw_, bh_)
            drop = QPainterPath()
            drop.addRoundedRect(blob, min(bh_ / 2, 30), min(bh_ / 2, 30))
            path = path.united(drop)
            dx = center - path.boundingRect().center().x()
            path.translate(dx, 0)
            for rect in (pill, bub, wp, bub2, blob):
                if not rect.isEmpty():
                    rect.translate(dx, 0)
        return pill, bub, path, wp, bub2, blob

    # ---------- мышь ----------

    def enterEvent(self, event):
        self.leave_timer.stop()
        self.hover_check(event.position())

    def over_capsule(self, pos):
        return (self.view is not None and self.view[0] != "line" and self.shapes()[0].contains(pos)
                and self.over_island(pos) and not self.over_arrows(pos))

    def confirm_hover(self):
        # A drop may have moved under a stationary cursor during the hover delay.
        if self.isVisible() and self.over_capsule(QPointF(self.mapFromGlobal(QCursor.pos()))):
            self.set_hover(True)

    def hover_check(self, pos):
        """Раскрываться только над самой капсулой: над каплей второго дела — нет (клик по ней — поменять местами)."""
        if self.over_capsule(pos):
            if not self.hover and not self.enter_timer.isActive():
                self.enter_timer.start()
        else:
            self.enter_timer.stop()

    def over_arrows(self, pos):
        """Мышь над ⏮ ⏯ ⏭ свёрнутой капсулы с музыкой: тут не раскрываться, иначе по ним не попасть."""
        if self.hover or self.view not in (("music", False), ("music", "mini")):
            return False
        return any(self.buttons[n].contains(pos) for n in ("prev", "play", "next") if n in self.buttons)

    def leaveEvent(self, event):
        self.enter_timer.stop()
        self.leave_timer.start()
        if self._cursor_pos is not None:
            self._cursor_pos = None
            self.repaint_area()
        self.unsetCursor()

    def set_hover(self, on):
        if on == self.hover:
            return
        self.hover = on
        if not on:
            self.peek_until = 0
        self.retarget()

    def drag_to(self, pos):
        """Ползунок под мышью: громкость меняется сразу, перемотка — когда отпустят (Spotify не любит частую)."""
        bar = self.bars.get(self.drag)
        if bar is None or bar.width() <= 0:
            return
        f = max(0.0, min(1.0, (pos.x() - bar.left()) / bar.width()))
        if self.drag == "vol":
            self.audio.set(f)
            self.vol = self.audio.read()
            if self.toast and self.toast["kind"] == "volume":
                self.toast["until"] = time.monotonic() + 1.8
        elif self.drag == "bright":
            pct = round(f * 100)
            if sense.set_display_brightness(pct):
                self.brightness_val = pct
            if self.toast and self.toast["kind"] == "brightness":
                self.toast["level"] = pct
                self.toast["until"] = time.monotonic() + 1.8
        else:
            self.drag_value = f
        self.repaint_area()

    def mouseReleaseEvent(self, event):
        self.swipe_from = None
        if self.drag is None:
            return
        self.drag_to(event.position())
        if self.drag == "seek" and self.music and "seek" in self.bars:
            sec = self.drag_value * (self.music.get("duration") or 0)
            Media.get().command("seek", sec)
            self.music = {**self.music, "position": sec, "read": time.monotonic()}
        self.drag = None
        self.repaint_area()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self.drag is not None:
            self.drag_to(pos)
            return
        start = getattr(self, "swipe_from", None)
        if start is not None and event.buttons() & Qt.LeftButton:
            dx, dy = pos.x() - start.x(), pos.y() - start.y()
            if dy < -SWIPE and abs(dy) > abs(dx):  # смахнули вверх — свернуть в линию
                self.swipe_from = None
                if self.view and self.view[0] == "call":
                    self.call_hidden = True  # звонок — тоже в линию, раз смахнули его сами
                self.set_line(True)
                return
        self.hover_check(pos)
        old_pos = self._cursor_pos
        self._cursor_pos = pos if self.over_island(pos) else None
        if self._cursor_pos != old_pos:
            self.repaint_area()
        hot = any(r.contains(pos) for r in self.buttons.values()) or self.bubble_rect.contains(pos) \
            or self.bubble2_rect.contains(pos) \
            or self.wpill_rect.contains(pos)
        self.setCursor(Qt.PointingHandCursor if hot and self.over_island(pos) else Qt.ArrowCursor)

    def mousePressEvent(self, event):
        pos = event.position()
        self.swipe_from = None
        if not self.over_island(pos):
            return
        if event.button() == Qt.LeftButton and self.view and self.view[0] == "line":
            self.set_line(False)  # клик по линии — остров снова целиком
            return
        if event.button() == Qt.LeftButton:
            self.swipe_from = pos  # вдруг это смах вверх (см. mouseMoveEvent)
        if event.button() == Qt.RightButton:
            menu = _make_menu(bool(DARK))
            if settings.get("hoversage_drop", False) and self.hs_summary and self.hs_summary.get("live_count", 0) > 0:
                menu.addAction(tr("AI-лимиты (Hoversage)"), lambda: (self.peek("hoversage", 8), self.poll()))
            menu.addAction(tr("Настройки…"), self.open_settings)
            line = bool(settings.get("line", False))
            def to_line(on=not line):
                if on and self.view and self.view[0] == "call":
                    self.call_hidden = True  # как смах вверх: звонок тоже в линию
                self.set_line(on)
            menu.addAction(tr("Развернуть из линии") if line else tr("Свернуть в линию"), to_line)
            menu.addAction(tr("Выключить остров (включить — в трее)"), lambda: self.set_enabled(False))
            menu.exec(event.globalPosition().toPoint())
            return
        if event.button() != Qt.LeftButton:
            return
        kind = self.view[0] if self.view else None
        if self.wbub.x > 0.5 and self.wpill_rect.contains(pos):  # пилюля погоды — раскрыть карточку погоды
            self.open_weather_pill(pos)
            return
        if self.bubble2.x > 0.5 and self.bubble2_rect.contains(pos):  # вторая капля — её дело в центр
            self.primary()
            target_kind = self.third
            self.start_swap(self.bubble2_rect, target_kind)
            if target_kind == "hoversage":
                self.peek("hoversage", 8)
            else:
                self.pinned = target_kind
            self.toast = None
            self.poll()
            self.ripple(pos, self.kind_color(target_kind))
            return
        if self.bubble.x > 0.5 and self.bubble_rect.contains(pos):
            target_kind = self.primary()[1]
            self.start_swap(self.bubble_rect, target_kind)
            if target_kind == "hoversage":
                self.peek("hoversage", 8)
            else:
                self.pinned = target_kind
            self.toast = None
            self.poll()  # сначала пересчитать дела (всплывашки уже нет), потом волна
            self.ripple(pos, self.kind_color(target_kind))
            return
        if not self.shapes()[0].contains(pos):
            return
        for name, rect in self.buttons.items():
            if rect.contains(pos) and name in self.bars:  # ползунок — тянуть, без волны
                self.drag = name
                self.drag_to(pos)
                return
            if rect.contains(pos):
                self.ripple(rect.center(), self.kind_color(kind))
                self.press(name)
                return
        self.ripple(pos, self.kind_color(kind))
        if kind == "toast":  # клик по сообщению — убрать его (скриншот — сперва открыть)
            if self.toast and self.toast["kind"] == "shot":
                self.open_shot()
            elif self.toast and self.toast["kind"] == "quota":
                open_hoversage()
            elif self.toast and self.toast["kind"] == "notif" and self.toast.get("link"):
                os.startfile(self.toast["link"])
            self.toast = None
            self.poll()
        elif not self.expanded():
            self.hover = True
            self.retarget()

    def over_island(self, pos):
        """Мышь над самим островом (капсула, капли, пилюля погоды, кнопки, линия), а не над ореолом вокруг."""
        pill, _, path, *_ = self.shapes()
        if self.view and self.view[0] == "line" and pill.height() < H * 0.6:
            return QRectF(pill.left(), 0, pill.width(), pill.bottom() + 1).contains(pos)
        return path.contains(pos)

    def update_pass_through(self):
        if not self.isVisible():
            return
        has_glow = skins.glow_colors() is not None
        if not has_glow and not self.pass_through:
            if self.pass_timer.interval() != 500:
                self.pass_timer.setInterval(500)
            return
        cur = QCursor.pos()
        near_top = cur.y() <= self.y() + WIN_H + 80
        want_int = 40 if near_top else 200
        if self.pass_timer.interval() != want_int:
            self.pass_timer.setInterval(want_int)
        want = False
        if (has_glow and self.drag is None and not QApplication.mouseButtons()
                and QApplication.activePopupWidget() is None):
            want = not near_top or not self.over_island(QPointF(self.mapFromGlobal(cur)))
        if want == self.pass_through:
            return
        self.pass_through = want
        hwnd = int(self.winId())
        u32 = ctypes.windll.user32
        ex = u32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
        if want:
            self._ex_layered = bool(ex & 0x80000)
            ex |= 0x20 | 0x80000              # WS_EX_TRANSPARENT (+ LAYERED — без него мышь не проходит)
        else:
            ex &= ~0x20
            if not getattr(self, "_ex_layered", True):
                ex &= ~0x80000
        u32.SetWindowLongW(hwnd, -20, ex)
        self.update()  # Windows после смены стиля может показать старый кадр — перерисовать целиком
        if want:
            self.enter_timer.stop()
            if self._cursor_pos is not None:
                self._cursor_pos = None
            if self.hover and not self.leave_timer.isActive():
                self.leave_timer.start()

    def mouseDoubleClickEvent(self, event):
        """Открыть приложение того, что на острове (плеер, помощник, погоду) — двойным кликом, чтобы случайный
        клик по раскрытому острову не выбрасывал в другое окно."""
        if event.button() != Qt.LeftButton or not self.view:
            return
        pos = event.position()
        if not self.over_capsule(pos):
            return
        if any(r.contains(pos) for r in self.buttons.values()) or self.view[0] in ("toast", "line"):
            return  # кнопки и сообщения — своими кликами
        kind = self.view[0]
        if kind == "music":
            os.startfile(player_uri((self.music or {}).get("source"), (self.music or {}).get("app", "")))
        elif kind == "agent" and self.agent[0]:
            ag.open_app(self.agent[0])
        elif kind == "weather" and self.wx:
            import urllib.parse
            os.startfile("https://www.google.com/search?q=" + urllib.parse.quote(tr("погода") + " " + self.wx.get("city", "")))
        elif kind == "hoversage":
            open_hoversage()

    def press(self, name):
        now = time.time()
        if name in ("shuffle", "repeat") and self.music:  # сразу показать новое, не ждать опроса
            value = (not self.music.get("shuffle")) if name == "shuffle" else \
                {0: 2, 2: 1, 1: 0}[self.music.get("repeat") or 0]
            Media.get().command(name, value)
            self.music = {**self.music, name: value}
            self.repaint_area()
            return
        if name == "hs_open":
            open_hoversage()
            return
        if name == "c_open":
            call = self.call_state()
            if call and call.get("open"):
                os.startfile(call["open"])
            return
        if name == "c_end":
            call = self.call_state()
            if call and time.monotonic() - self.hanging > 4:
                self.hanging = time.monotonic()
                exe = call["exe"]
                hangup.hang_up(exe, lambda pressed: self.hung.emit((exe, pressed)))
                self.repaint_area()
            return
        if name in ("prev", "play", "next"):
            Media.get().command(name)
            if name == "play" and self.music:  # сразу перерисовать кнопку, не ждать опроса
                self.music = {**self.music, "playing": not self.music["playing"], "position": self.music_pos(),
                              "read": time.monotonic()}
                self.last_play = time.monotonic()
            self.update()
            return
        if name.startswith("t_"):
            c = timer_cfg()
            if name == "t_play":
                if c.get("end"):
                    ch = {"left": timer_left(c, now), "end": None}
                else:
                    ch = {"end": now + (timer_left(c, now) or c["duration"]), "left": None}
            elif name == "t_add":
                if c.get("end"):
                    ch = {"end": c["end"] + 60}
                elif c.get("left") == 0:  # дозвенел — ещё минуту
                    ch = {"end": now + 60, "left": None}
                else:
                    ch = {"left": timer_left(c, now) + 60}
            else:
                ch = {"end": None, "left": None}
            self.done_seen = None
            widgets.patch("timer", ch)
        else:
            c = focus_cfg()
            if name == "f_play":
                if c.get("end"):
                    ch = {"left": focus_left(c, now), "end": None}
                else:
                    ch = {"end": now + float(c.get("left", focus_length(c))), "left": None}
                self.focus_ready_until = 0
            else:
                ch = {"end": None, "left": None, "mode": "work"}
                self.focus_ready_until = 0
            widgets.patch("focus", ch)
            self.focus_prev = None
        self.poll()

    # ---------- рисование ----------

    def kind_color(self, kind):
        if kind == "music":
            c = QColor(self.color) if self.color is not None else QColor(GREEN)
            if DARK and c.lightness() < 120:  # тёмная обложка на тёмном стекле — светлее, иначе не видно
                c = c.lighter(170)
            elif not DARK and c.lightness() > 150:  # светлая обложка на светлом стекле — темнее
                c = c.darker(190)
            return c
        if kind == "timer":
            return RED if self.state_of("timer") == "done" else ORANGE
        if kind == "focus":
            return GREEN if self.state_of("focus") == "break" else TOMATO
        if kind == "agent":
            return ag.color(self.agent[0], self.state_of("agent"), FG)
        if kind == "call":
            call = self.call_state()
            return QColor(call["color"]) if call else QColor(GREEN)
        if kind == "privacy":
            return CAM if (self.sense.state.get("cam")) else MIC
        if kind == "weather":
            return QColor("#5ab8ff")
        if kind == "hoversage":
            hs = getattr(self, "hs_summary", None) or {}
            used = hs.get("max_used", 0.0)
            if used >= 95.0:
                return RED
            if used >= 75.0:
                return ORANGE
            return QColor(hs.get("accent") or "#10e88a")
        if kind == "newyear":
            return GOLD
        if kind == "toast" and self.toast:
            if self.toast["kind"] == "notif":
                return QColor(self.toast.get("color", "#8e8e93"))
            if self.toast["kind"] == "quota":
                return RED if self.toast.get("status") == "rate_limited" or self.toast.get("used", 0) >= 95 else ORANGE
            return BLUE if self.toast["kind"] in ("clip", "device") else QColor(FG)
        return QColor(FG)

    def juice(self):
        """Замутнение в минусе (как у виджетов) -> насколько сочнее цвета под стеклом: 0..1."""
        haze = self.look["haze"]
        return 0.0 if haze >= 0 else min(1.0, haze / -50)

    def tint(self):
        """Дымка поверх размытого: цвет и плотность — как у виджетов (замутнение; без акрила — заливка)."""
        look = self.look
        if not look["acrylic"]:
            a = max(0.3, min(1.0, look["fill"] / 100))
        else:
            t = max(0, min(100, look["haze"])) / 100
            a = 0.45 + 0.52 * t ** 0.9 if DARK else 0.40 + 0.55 * t ** 0.5
        a = min(0.98, a)
        return QColor(10, 10, 14, int(a * 255)) if DARK else QColor(242, 242, 246, int(a * 255))

    def chrome(self, path):
        """Стекло + блик + кромка одной картинкой (кэш: форма, снимок под островом, настройки стекла)."""
        key = (self._shape_key, self.bg_gen, self.devicePixelRatioF(), skins.version,
               tuple(sorted(self.look.items())), DARK, self.view and self.view[0] == "line")
        if getattr(self, "_chrome_key", None) == key:
            return self._chrome_pm
        dpr = self.devicePixelRatioF()
        pm = QPixmap(round(WIN_W * dpr), round(WIN_H * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        # Floating multi-layer ambient + contact shadow beneath the island assembly
        is_line = bool(self.view and self.view[0] == "line")
        if not is_line:
            p.save()
            p.setPen(Qt.NoPen)
            for dy, spread, alpha in ((10.0, 4.0, 14 if DARK else 11), (6.0, 2.5, 22 if DARK else 16),
                                      (3.0, 1.0, 32 if DARK else 22), (1.5, 0.0, 38 if DARK else 20)):
                p.setBrush(QColor(0, 0, 0, alpha))
                if spread > 0:
                    p.setPen(QPen(QColor(0, 0, 0, alpha), spread * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                else:
                    p.setPen(Qt.NoPen)
                p.drawPath(path.translated(0.0, dy))
            p.restore()
        # стекло: размытое то, что под островом, притемнённое дымкой
        p.save()
        p.setClipPath(path)
        tint = self.tint()
        if self.bg is not None and self.look["acrylic"]:
            # дымка, насыщенность и притемнение уже в самом снимке (screen.frosted) — ровно как у виджетов
            p.drawImage(QRectF(0, 0, WIN_W, WIN_H), self.bg)
        else:  # без акрила (или снимка ещё нет) — плотнее, чтобы текст читался
            if self.look["acrylic"]:
                tint.setAlpha(max(tint.alpha(), 236))
            p.fillPath(path, tint)
        box = path.boundingRect()
        skin_tint = skins.tint_brush(box)
        if skin_tint is not None:
            brush, k = skin_tint
            p.setOpacity(k)
            p.fillPath(path, brush)
            p.setOpacity(1.0)
        # Subtle frosted micro-grain texture cached inside chrome
        p.setOpacity(0.36 if DARK else 0.18)
        p.drawTiledPixmap(box, skins.grain_pixmap())
        p.setOpacity(1.0)
        p.restore()
        # кромка: тонкий свет, ярче снизу, с оттенком дела
        glow = skins.glow_colors()
        if self.view and self.view[0] == "line":
            # у линии ореола нет: его почти прозрачные пиксели ловят мышь, и клик рядом с линией (по вкладке
            # браузера) раскрывал остров
            glow = None
        if glow is not None:  # «Неон»: мягкий ореол вокруг капсул — размытая кромка (раньше кольца давали полосы)
            gkey = (self._shape_key, skins.version)
            if getattr(self, "_glow_key", None) != gkey:
                self._glow_key = gkey
                self._glow_img = skins.glow_image(path, WIN_W, WIN_H, 0, glow[0], glow[1], strength=0.5,
                                                  spread=6, res=0.5)
            p.save()
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF(0, 0, WIN_W, WIN_H), self._glow_img)
            p.restore()
        skins.bevel(p, path, box, DARK, 0.6, cache=False)  # объём, как у виджетов (ColorOS 17)
        rim, width = skins.rim_pen(box, DARK)  # те же числа, что у карточки виджета
        p.setPen(QPen(rim, width))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()
        self._chrome_key, self._chrome_pm = key, pm
        return pm

    def paintEvent(self, event):
        a = max(0.0, min(1.0, self.alpha.x))
        self.buttons = {}
        self.bars = {}
        self.bubble_rect = QRectF()
        self.bubble2_rect = QRectF()
        self.wpill_rect = QRectF()
        if a <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.setOpacity(a)
        pill, bub, path, wp, bub2, blob = self.shapes()
        first, second = self.primary()
        now = time.monotonic()

        # стекло, блик и кромка меняются только с формой и снимком под островом — готовая картинка;
        # каждый кадр это одно копирование, а не размытое стекло, градиенты и обводка заново
        p.drawPixmap(0, 0, self.chrome(path))
        if self._cursor_pos is not None and not (self.view and self.view[0] == "line"):
            skins.specular_rim(p, path, path.boundingRect(), self._cursor_pos, 0.85, DARK, radius=135.0)
        if self.view and self.view[0] == "line" and pill.height() < H * 0.6:
            # линия: светлая полоска поверх стекла, чтобы её было видно на любом фоне; вокруг — почти
            # невидимое поле (иначе Windows пропускает мышь сквозь прозрачное и навести на линию нельзя)
            catch = QRectF(pill.left(), 0, pill.width(), pill.bottom() + 1)
            p.fillRect(catch, QColor(0, 0, 0, 2))
            k = 1 - max(0.0, min(1.0, (pill.height() - LINE_H) / (H * 0.6 - LINE_H)))
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(FG, 0.55 * k))
            p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        if self.ripples:  # волны от касаний
            p.save()
            p.setClipPath(path)
            for center, t0, rc in self.ripples:
                t = (now - t0) / 0.8
                c = center if center is not None else QPointF(pill.center().x(),
                                                              pill.top() + min(pill.height(), 60) / 2)
                rad = 12 + ease(t) * max(pill.width(), 120) * 0.75
                grad = QRadialGradient(c, rad)
                grad.setColorAt(0, with_alpha(rc, 0))
                grad.setColorAt(0.82, with_alpha(rc, 0.20 * (1 - t)))
                grad.setColorAt(1, with_alpha(rc, 0))
                p.fillRect(QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), grad)
            p.restore()

        # содержимое: старое уходит за первую треть, новое проявляется со второй четверти и «доплывает»
        pill_path = QPainterPath()
        radius = min(pill.height() / 2, 30)
        pill_path.addRoundedRect(pill, radius, radius)
        out, inn = ease(self.fade / 0.35), ease((self.fade - 0.25) / 0.75)
        for view, alpha, scale in ((self.old_view, 1 - out, 1 - 0.06 * out), (self.view, inn, 0.94 + 0.06 * inn)):
            if view is None or alpha <= 0.01 or (view[0] == "toast" and not self.toast):
                continue
            tw, th = self.view_size(view)
            area = QRectF(pill.center().x() - tw / 2, TOP, tw, th)
            p.save()
            p.setClipPath(pill_path)
            p.setOpacity(a * alpha)
            p.translate(area.center().x(), TOP)
            p.scale(scale, scale)
            p.translate(-area.center().x(), -TOP)
            # The outgoing view must not leave clickable sliders behind.
            self.buttons, self.bars = {}, {}
            getattr(self, f"draw_{view[0]}")(p, area, view[1])
            if view is not self.view:
                self.buttons, self.bars = {}, {}
            else:
                transform = p.worldTransform()
                self.buttons = {n: transform.mapRect(r).intersected(pill) for n, r in self.buttons.items()}
                self.bars = {n: transform.mapRect(r) for n, r in self.bars.items()}
            p.restore()
        self.privacy_dot(p, pill)
        p.setClipPath(path)
        if wp.width() > WPILL_W * 0.6 and self.wx and self.want_wpill:
            self.wpill_rect = wp
            p.save()
            p.setOpacity(a * min(1.0, (wp.width() / WPILL_W - 0.6) / 0.4))
            if self._cursor_pos is not None and wp.contains(self._cursor_pos):
                p.setPen(Qt.NoPen)
                p.setBrush(soft(26))
                p.drawRoundedRect(wp, wp.height() / 2, wp.height() / 2)
            self.draw_wpill(p, wp)
            p.restore()
        if bub.height() > H * 0.6 and second and self.want_bubble and self.bubble.target:
            self.bubble_rect = bub
            p.save()
            p.setOpacity(a * min(1.0, (bub.height() / H - 0.6) / 0.4))
            if self._cursor_pos is not None and bub.contains(self._cursor_pos):
                p.setPen(Qt.NoPen)
                p.setBrush(soft(26))
                p.drawRoundedRect(bub, bub.height() / 2, bub.height() / 2)
            self.draw_mini(p, bub, second)
            p.restore()
        if not blob.isEmpty() and self.swap:  # летящая капля несёт своё содержимое и растворяет его в капсуле
            fade = max(0.0, 1 - self.swap_progress() / 0.3)
            if fade > 0.01:
                p.save()
                p.setOpacity(a * fade)
                kind = self.swap[2]
                look = QRectF(blob.left(), blob.center().y() - H / 2, max(H, min(blob.width(), self.swap[1].width())), H)
                if kind == "weather":
                    self.draw_wpill(p, look)
                else:
                    self.draw_mini(p, look, kind)
                p.restore()
        third = getattr(self, "third", None)
        if bub2.height() > H * 0.6 and third and self.want_bubble2 and self.bubble2.target:
            self.bubble2_rect = bub2
            p.save()
            p.setOpacity(a * min(1.0, (bub2.height() / H - 0.6) / 0.4))
            if self._cursor_pos is not None and bub2.contains(self._cursor_pos):
                p.setPen(Qt.NoPen)
                p.setBrush(soft(26))
                p.drawRoundedRect(bub2, bub2.height() / 2, bub2.height() / 2)
            self.draw_mini(p, bub2, third)
            p.restore()

    # музыка

    def eq(self, p, x, cy, playing, height=12, bar=3.0):
        """Эквалайзер: 4 столбика пляшут, пока играет; на паузе — низкие."""
        t = time.monotonic()
        color = QColor(self.kind_color("music"))
        # цвет — от обложки, но заметный: на тёмном стекле не темнее и не серее порога (тёмная обложка давала
        # тусклые серо-фиолетовые столбики), на светлом — не светлее
        h_, s_, l_, _ = color.getHsl()
        if DARK:
            color.setHsl(h_, max(s_, 150), max(l_, 175))
        else:
            color.setHsl(h_, max(s_, 150), min(l_, 110))
        height, bar = height + 2, bar + 0.5
        p.setPen(Qt.NoPen)
        for i, (sp, ph) in enumerate(((7.0, 0.0), (9.5, 1.3), (6.2, 2.1), (8.3, 0.7))):
            hgt = 4 + (height - 4) * abs(math.sin(t * sp + ph)) ** 1.4 if playing else 4
            r = QRectF(x + i * (bar + 2.5), cy - hgt / 2, bar, hgt)
            p.setBrush(with_alpha(color, 0.28))  # лёгкое свечение вокруг столбика
            p.drawRoundedRect(r.adjusted(-1.5, -1.5, 1.5, 1.5), bar / 2 + 1.5, bar / 2 + 1.5)
            grad = QLinearGradient(0, cy - hgt / 2, 0, cy + hgt / 2)
            grad.setColorAt(0, color.lighter(125))
            grad.setColorAt(1, color)
            p.setBrush(grad)
            p.drawRoundedRect(r, bar / 2, bar / 2)

    def cover(self, p, rect, rad, img=None):
        clip = QPainterPath()
        clip.addRoundedRect(rect, rad, rad)
        if img is None and self.music:
            img = self.music.get("cover")
        if img is not None:
            p.save()
            p.setClipPath(clip, Qt.IntersectClip)
            crop = min(img.width(), img.height())
            p.drawImage(rect, img, QRectF((img.width() - crop) / 2, (img.height() - crop) / 2, crop, crop))
            p.restore()
            p.setPen(QPen(soft(40), 1))
            p.setBrush(Qt.NoBrush)
            p.drawPath(clip)
        else:  # нота
            p.setPen(Qt.NoPen)
            p.setBrush(soft(40))
            p.drawPath(clip)
            c = rect.center()
            k = rect.width() / 24
            p.setBrush(FG)
            p.drawEllipse(QPointF(c.x() - 3 * k, c.y() + 4 * k), 3 * k, 2.4 * k)
            p.drawRect(QRectF(c.x() - 0.6 * k, c.y() - 7 * k, 1.6 * k, 11 * k))
            p.drawRect(QRectF(c.x() - 0.6 * k, c.y() - 7 * k, 5.5 * k, 1.8 * k))

    def track_arrows(self, p, r, playing):
        """⏮ ⏯ ⏭ у правого края свёрнутой капсулы (обычной и «сменился трек»): переключать и ставить на паузу,
        не раскрывая."""
        for name, dx in (("prev", -84), ("play", -52), ("next", -20)):
            c = QPointF(r.right() + dx, r.center().y())
            hit_r = QRectF(c.x() - 15, r.top(), 30, r.height())  # по высоте всей капсулы — легко попасть
            self.buttons[name] = hit_r
            if self._cursor_pos is not None and hit_r.contains(self._cursor_pos):
                p.setPen(Qt.NoPen)
                p.setBrush(soft(36))
                p.drawEllipse(c, 12.5, 12.5)
            p.save()
            p.translate(c)
            p.scale(0.82, 0.82)  # значки те же, что в раскрытой карточке, чуть мельче под высоту капсулы
            glyph(p, name, QPointF(0, 0), FG, playing)
            p.restore()

    def draw_music(self, p, r, big):
        s = self.music
        if not s:
            return
        playing = s.get("playing")
        color = self.kind_color("music")
        if big == "mini":  # сменился трек: обложка, название · исполнитель, эквалайзер и ⏮ ⏯ ⏭
            if self.color is not None:
                wash = QRadialGradient(QPointF(r.left() + 26, r.center().y()), 96)
                wash.setColorAt(0.0, with_alpha(color, 0.24 if DARK else 0.16))
                wash.setColorAt(1.0, with_alpha(color, 0.0))
                p.fillRect(r, wash)
            self.cover(p, QRectF(r.left() + 6, r.top() + 6, 24, 24), 8)
            self.track_arrows(p, r, playing)
            x, w = r.left() + 40, r.width() - 40 - 46 - 96
            title = s.get("title") or "—"
            f1, f2 = font(13), font(12, "Segoe UI")
            tw = min(QFontMetricsF(f1).horizontalAdvance(title), w)
            p.setFont(f1)
            p.setPen(FG)
            p.drawText(QRectF(x, r.top(), tw + 1, r.height()), Qt.AlignLeft | Qt.AlignVCenter, elide(title, f1, w))
            if s.get("artist") and w - tw > 30:
                p.setFont(f2)
                p.setPen(DIM)
                p.drawText(QRectF(x + tw + 6, r.top(), w - tw - 6, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                           elide(s["artist"], f2, w - tw - 6))
            self.eq(p, r.right() - 36 - 96, r.center().y(), playing)
            return
        if not big:  # капсула: обложка, эквалайзер и ⏮ ⏯ ⏭ — переключать и ставить на паузу, не раскрывая
            if self.color is not None:
                wash = QRadialGradient(QPointF(r.left() + 26, r.center().y()), 80)
                wash.setColorAt(0.0, with_alpha(color, 0.24 if DARK else 0.16))
                wash.setColorAt(1.0, with_alpha(color, 0.0))
                p.fillRect(r, wash)
            self.cover(p, QRectF(r.left() + 6, r.top() + 6, 24, 24), 8)
            self.eq(p, r.left() + 40, r.center().y(), playing)
            self.track_arrows(p, r, playing)
            return
        # Ambient album-art color wash inside the expanded music glass card
        if self.color is not None:
            bloom = QRadialGradient(QPointF(r.left() + 58, r.top() + 52), r.width() * 0.62)
            bloom.setColorAt(0.0, with_alpha(color, 0.28 if DARK else 0.18))
            bloom.setColorAt(0.55, with_alpha(color, 0.08 if DARK else 0.05))
            bloom.setColorAt(1.0, with_alpha(color, 0.0))
            p.fillRect(r, bloom)
        art_r = QRectF(r.left() + 16, r.top() + 16, 66, 66)
        # Soft luminous album shadow/halo
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(color, 0.30 if DARK else 0.20))
        p.drawRoundedRect(art_r.adjusted(-2, 2, 2, 4), 18, 18)
        self.cover(p, art_r, 16)
        # Subtle sleeve gloss
        gloss = QLinearGradient(art_r.topLeft(), art_r.bottomRight())
        gloss.setColorAt(0.0, QColor(255, 255, 255, 38))
        gloss.setColorAt(0.45, QColor(255, 255, 255, 0))
        p.setBrush(gloss)
        p.drawRoundedRect(art_r, 16, 16)
        x, w = r.left() + 98, r.width() - 98 - 54
        p.setFont(font(15))
        p.setPen(FG)
        p.drawText(QRectF(x, r.top() + 22, w, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   elide(s.get("title") or "—", font(15), w))
        p.setFont(font(12, "Segoe UI"))
        p.setPen(DIM)
        p.drawText(QRectF(x, r.top() + 46, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   elide(s.get("artist") or "", font(12, "Segoe UI"), w))
        self.eq(p, r.right() - 40, r.top() + 33, playing, 16, 3.5)
        # прогресс с цветным бегущим светом кометы в тон обложке
        pos, dur = self.music_pos(), s.get("duration") or 0
        bar = QRectF(r.left() + 58, r.top() + 98, r.width() - 116, 5)
        if dur and s.get("can_seek", True):  # ползунок: клик или перетаскивание — перемотка
            self.buttons["seek"] = bar.adjusted(-8, -11, 8, 11)
            self.bars["seek"] = bar
            if self.drag == "seek":  # тянут — показываем, куда, пока не отпустят
                pos = self.drag_value * dur
        # комета: нажали на полоску — стягивается в точку, её и тянут
        self.comet.set(1 if self.drag == "seek" else 0)
        frac = pos / dur if dur else 0.0
        skins.paint_comet(p, bar, frac, FG, self.comet.value(), glow=color if self.color is not None else None)
        if self.drag == "seek" and dur:
            hx = bar.left() + bar.height() / 2 + (bar.width() - bar.height()) * max(0.0, min(1.0, frac))
            bub_r = QRectF(hx - 22, bar.top() - 24, 44, 18)
            p.setPen(QPen(soft(60), 1))
            p.setBrush(QColor(18, 20, 28, 225) if DARK else QColor(250, 250, 254, 235))
            p.drawRoundedRect(bub_r, 6, 6)
            p.setFont(font(10, "Bahnschrift SemiBold"))
            p.setPen(FG)
            p.drawText(bub_r, Qt.AlignCenter, mmss(pos))
        p.setFont(font(11, "Bahnschrift"))
        p.setPen(DIM)
        p.drawText(QRectF(r.left() + 12, bar.center().y() - 8, 40, 16), Qt.AlignRight | Qt.AlignVCenter, mmss(pos))
        p.drawText(QRectF(bar.right() + 6, bar.center().y() - 8, 40, 16), Qt.AlignLeft | Qt.AlignVCenter, mmss(dur))
        cy, cx = r.bottom() - 28, r.center().x()
        for name, dx, rad in (("shuffle", -118, 14), ("prev", -60, 16), ("play", 0, 21), ("next", 60, 16),
                              ("repeat", 118, 14)):
            if name in ("shuffle", "repeat") and not s.get("can_" + name, True):
                continue
            rect = QRectF(cx + dx - rad, cy - rad, 2 * rad, 2 * rad)
            self.buttons[name] = rect
            hov = self._cursor_pos is not None and rect.contains(self._cursor_pos)
            if name in ("shuffle", "repeat"):  # как в Spotify: включено — зелёным и точка снизу
                if hov:
                    p.setPen(Qt.NoPen)
                    p.setBrush(soft(32))
                    p.drawEllipse(rect.adjusted(-2, -2, 2, 2))
                on = s.get("shuffle") if name == "shuffle" else s.get("repeat")
                toggle_glyph(p, name, rect.center(), GREEN if on else (FG if hov else DIM), s.get("repeat") == 1)
                if on:
                    p.setPen(Qt.NoPen)
                    p.setBrush(GREEN)
                    p.drawEllipse(QPointF(rect.center().x(), rect.center().y() + 11), 1.6, 1.6)
            elif name == "play":
                if hov:
                    p.setPen(Qt.NoPen)
                    p.setBrush(with_alpha(color if self.color is not None else FG, 0.32))
                    p.drawEllipse(rect.adjusted(-3.5, -3.5, 3.5, 3.5))
                p.setPen(Qt.NoPen)
                p.setBrush(FG)
                p.drawEllipse(rect)
                glyph(p, name, rect.center(), INV, playing)
            else:
                if hov:
                    p.setPen(Qt.NoPen)
                    p.setBrush(soft(36))
                    p.drawEllipse(rect.adjusted(-2, -2, 2, 2))
                glyph(p, name, rect.center(), FG, playing)

    # таймер и помидор

    def ring(self, p, c, rad, width, frac, color):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(with_alpha(color, 0.22), width))
        p.drawEllipse(c, rad, rad)
        if frac > 0:
            box = QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad)
            span = int(-360 * 16 * min(1.0, frac))
            p.setPen(QPen(with_alpha(color, 0.24), width + 4.5, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(box, 90 * 16, span)
            p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(box, 90 * 16, span)

    def timer_look(self):
        c = timer_cfg()
        st = self.state_of("timer") or "pause"
        left = timer_left(c, time.time())
        total = max(c["duration"], left) or 1
        if st == "done":
            return st, 0, 1.0, with_alpha(RED, 0.55 + 0.45 * abs(math.sin(time.monotonic() * 4)))
        return st, left, left / total, ORANGE if st == "run" else DIM

    def focus_look(self):
        c = focus_cfg()
        st = self.state_of("focus") or "pause"
        if st == "ready":
            pulse = 0.55 + 0.45 * abs(math.sin(time.monotonic() * 3))
            return st, focus_length(c, "work"), 1.0, with_alpha(TOMATO, pulse)
        left = focus_left(c, time.time())
        total = focus_length(c) or 1
        color = GREEN if st == "break" else TOMATO if st == "work" else DIM
        return st, left, left / total, color

    def big_counter(self, p, r, label, text, color, ring_frac, ring_color, buttons, accent_btn):
        """Раскрытые таймер и помидор: кольцо, подпись, крупное время, кнопки справа."""
        self.ring(p, QPointF(r.left() + 50, r.center().y()), 27, 5, ring_frac, ring_color)
        p.setFont(font(12, "Segoe UI"))
        p.setPen(DIM)
        p.drawText(QRectF(r.left() + 96, r.top() + 18, 170, 18), Qt.AlignLeft | Qt.AlignVCenter, label)
        size = 34 if len(text) <= 6 else 24
        p.setFont(font(size, "Bahnschrift SemiBold"))
        p.setPen(color)
        p.drawText(QRectF(r.left() + 94, r.top() + 36, 170, 46), Qt.AlignLeft | Qt.AlignVCenter, text)
        cy = r.center().y()
        xs = {2: (r.right() - 86, r.right() - 38), 3: (r.right() - 130, r.right() - 86, r.right() - 38)}[len(buttons)]
        for (name, kind, playing), x in zip(buttons, xs):
            rad = 21 if kind == "play" else 17
            rect = QRectF(x - rad, cy - rad, 2 * rad, 2 * rad)
            self.buttons[name] = rect
            hov = self._cursor_pos is not None and rect.contains(self._cursor_pos)
            p.setPen(Qt.NoPen)
            if hov and kind == "play":
                p.setBrush(with_alpha(accent_btn, 0.34))
                p.drawEllipse(rect.adjusted(-3.5, -3.5, 3.5, 3.5))
            p.setBrush((accent_btn.lighter(112) if hov else accent_btn) if kind == "play" else soft(54 if hov else 34))
            p.drawEllipse(rect)
            m = rect.center()
            if kind == "reset":  # крестик
                p.setPen(QPen(FG, 2.2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(m.x() - 5, m.y() - 5), QPointF(m.x() + 5, m.y() + 5))
                p.drawLine(QPointF(m.x() + 5, m.y() - 5), QPointF(m.x() - 5, m.y() + 5))
            elif kind == "add":
                p.setFont(font(13, "Bahnschrift SemiBold"))
                p.setPen(FG)
                p.drawText(rect, Qt.AlignCenter, "+1")
            else:
                glyph(p, "play", m, INV, playing)

    def small_counter(self, p, r, frac, color, text):
        self.ring(p, QPointF(r.left() + 20, r.center().y()), 9, 3, frac, color)
        p.setFont(font(17 if len(text) <= 6 else 14, "Bahnschrift SemiBold"))
        p.setPen(color)
        p.drawText(QRectF(r.left() + 40, r.top(), r.width() - 56, r.height()), Qt.AlignRight | Qt.AlignVCenter, text)

    def draw_clock(self, p, r, big):
        """Время (как в часах Windows: 24/12 ч по системе); раскрыт наведением — с секундами и датой."""
        from PySide6.QtCore import QDateTime, QLocale
        now = QDateTime.currentDateTime()
        loc = QLocale(lang.LANG) if lang.LANG else QLocale.system()
        twelve = "AP" in QLocale.system().timeFormat(QLocale.ShortFormat).upper()
        p.setPen(FG)
        if not big:
            text = loc.toString(now.time(), "h:mm AP" if twelve else "HH:mm")
            p.setFont(font(17 if len(text) <= 5 else 14, "Bahnschrift SemiBold"))
            p.drawText(r, Qt.AlignCenter, text)
            return
        text = loc.toString(now.time(), "h:mm:ss AP" if twelve else "HH:mm:ss")
        date = loc.toString(now.date(), "ddd, d MMM")
        # Subtle glowing live indicator dot on the left for balanced horizontal rhythm
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(BLUE, 0.30))
        p.drawEllipse(QPointF(r.left() + 18, r.center().y()), 5.0, 5.0)
        p.setBrush(with_alpha(BLUE, 0.92))
        p.drawEllipse(QPointF(r.left() + 18, r.center().y()), 2.4, 2.4)
        p.setFont(font(15 if twelve else 17, "Bahnschrift SemiBold"))
        p.setPen(FG)
        tw = p.fontMetrics().horizontalAdvance(text)
        p.drawText(QRectF(r.left() + 28, r.top(), tw + 6, r.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setFont(font(13))
        p.setPen(DIM)
        p.drawText(QRectF(r.left() + 34 + tw, r.top(), r.right() - (r.left() + 34 + tw) - 18, r.height()),
                   Qt.AlignRight | Qt.AlignVCenter, date)

    # ---------- Новый год ----------

    def tree_icon(self, p, c, size=11.0):
        """Ёлочка: три яруса, звёздочка сверху."""
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#30d158"))
        for i, (w, y) in enumerate(((0.55, -0.55), (0.8, -0.15), (1.0, 0.3))):
            path = QPainterPath()
            path.moveTo(c.x(), c.y() + (y - 0.45) * size)
            path.lineTo(c.x() + w * size * 0.75, c.y() + y * size + 0.25 * size)
            path.lineTo(c.x() - w * size * 0.75, c.y() + y * size + 0.25 * size)
            path.closeSubpath()
            p.drawPath(path)
        p.setBrush(QColor("#8a5a2b"))
        p.drawRect(QRectF(c.x() - size * 0.12, c.y() + size * 0.55, size * 0.24, size * 0.3))
        p.setBrush(GOLD)
        p.drawEllipse(QPointF(c.x(), c.y() - size * 1.0), size * 0.16, size * 0.16)
        p.restore()

    def fireworks(self, p, r, t):
        """Салют внутри капсулы: вспышки в разных местах, искры разлетаются и гаснут. t — секунд после полуночи."""
        import random as _r
        cols = ["#ffcf5a", "#ff5a6e", "#5ad1ff", "#7dff8a", "#ffffff", "#ff9f2e", "#c77dff"]
        p.save()
        p.setPen(Qt.NoPen)
        for j in range(int(t / 0.45) + 1):
            u = t - j * 0.45
            if u < 0 or u > 1.6:
                continue
            rnd = _r.Random(j * 7919 + 13)
            cx = r.left() + r.width() * rnd.uniform(0.1, 0.9)
            cy = r.top() + r.height() * rnd.uniform(0.2, 0.6)
            col = QColor(rnd.choice(cols))
            R = min(r.width(), r.height()) * rnd.uniform(0.35, 0.55)
            rr = R * (1 - math.exp(-3.5 * u))
            a = max(0.0, min(1.0, 1 - (u - 0.7) / 0.9))
            for k in range(34):
                ang = k / 34 * 6.283 + rnd.uniform(-0.1, 0.1)
                sp = rnd.uniform(0.6, 1.0)
                col.setAlpha(int(255 * a))
                p.setBrush(col)
                p.drawEllipse(QPointF(cx + math.cos(ang) * rr * sp, cy + math.sin(ang) * rr * sp + 14 * u * u),
                              2.2, 2.2)
        p.restore()

    def draw_newyear(self, p, r, big):
        ny, t = getattr(self, "ny", (None, 0.0))
        year = str(self.ny_year())
        if not big:
            self.tree_icon(p, QPointF(r.left() + 24, r.center().y() + 1), 9)
            if ny == "count":
                sec = max(0, math.ceil(t))
                text = f"0:{sec:02d}"
            else:
                text = year
            p.setPen(GOLD)
            p.setFont(font(17, "Bahnschrift SemiBold"))
            p.drawText(QRectF(r.left() + 40, r.top(), r.width() - 52, r.height()), Qt.AlignCenter, text)
            return
        if ny == "party":
            self.fireworks(p, r, t)
            k = min(1.0, t / 0.5)
            p.save()
            p.translate(r.center().x(), r.top() + 58)
            sc = 0.6 + 0.4 * (1 - math.exp(-6 * k) * math.cos(10 * k))
            p.scale(sc, sc)
            p.setPen(GOLD)
            p.setFont(font(46, "Bahnschrift SemiBold"))
            p.drawText(QRectF(-150, -32, 300, 64), Qt.AlignCenter, year)
            p.restore()
            p.setPen(FG)
            p.setFont(font(17))
            p.drawText(QRectF(r.left(), r.top() + 92, r.width(), 28), Qt.AlignCenter, tr("С Новым годом!"))
            return
        sec = max(0, math.ceil(t))
        frac = sec - t  # 0..1 внутри секунды: цифра «выпрыгивает» в начале
        self.tree_icon(p, QPointF(r.left() + 40, r.top() + 46), 15)
        p.setPen(DIM)
        p.setFont(font(13))
        p.drawText(QRectF(r.left() + 70, r.top() + 26, 200, 20), Qt.AlignLeft | Qt.AlignVCenter, tr("До Нового года"))
        p.setPen(GOLD)
        p.setFont(font(15, "Bahnschrift SemiBold"))
        p.drawText(QRectF(r.left() + 70, r.top() + 48, 200, 22), Qt.AlignLeft | Qt.AlignVCenter, year)
        p.save()
        cx, cy = r.right() - 80, r.top() + 64
        sc = 1.0 + 0.25 * max(0.0, 1 - (1 - frac) / 0.25) if sec <= 10 else 1.0
        p.translate(cx, cy)
        p.scale(sc, sc)
        p.setPen(FG)
        p.setFont(font(54 if sec <= 10 else 40, "Bahnschrift SemiBold"))
        p.drawText(QRectF(-80, -40, 160, 80), Qt.AlignCenter, str(sec) if sec <= 10 else f"0:{sec:02d}")
        p.restore()
        # полоска: сколько осталось от последней минуты
        bar = QRectF(r.left() + 24, r.bottom() - 26, r.width() - 48, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(FG, 0.15))
        p.drawRoundedRect(bar, 2.5, 2.5)
        p.setBrush(GOLD)
        p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * max(0.0, min(1.0, 1 - t / 60)), 5), 2.5, 2.5)

    def draw_timer(self, p, r, big):
        st, left, frac, color = self.timer_look()
        if not big:
            self.small_counter(p, r, frac, color, tr("Готово") if st == "done" else mmss(left))
            return
        label = {"run": tr("Таймер · идёт"), "pause": tr("Таймер · пауза"), "done": tr("Таймер")}[st]
        self.big_counter(p, r, label, tr("Время вышло") if st == "done" else mmss(left),
                         color if st != "pause" else FG, frac, color,
                         [("t_reset", "reset", False), ("t_add", "add", False), ("t_play", "play", st == "run")],
                         ORANGE)

    def draw_focus(self, p, r, big):
        st, left, frac, color = self.focus_look()
        count = focus_today(focus_cfg())
        if not big:
            self.small_counter(p, r, frac, color, tr("Пора!") if st == "ready" else mmss(left))
            return
        mode = {"work": tr("работа"), "break": tr("перерыв"), "pause": tr("пауза"), "ready": tr("перерыв окончен")}[st]
        label = tr("Фокус · {}").format(mode) + (tr(" · {} за день").format(count) if count else "")
        text = tr("За работу") if st == "ready" else mmss(left)
        running = st in ("work", "break")
        self.big_counter(p, r, label, text, color if st != "pause" else FG, frac, color,
                         [("f_reset", "reset", False), ("f_play", "play", running)],
                         GREEN if st == "break" else TOMATO)

    # AI-помощник (Claude Code, Codex, Antigravity)

    def draw_agent(self, p, r, big):
        who, _, s = self.agent
        st = self.state_of("agent") or "think"
        if not who:
            return
        text = ag.text(st)
        color = ag.color(who, st, FG)
        call = st in ("ask", "done", "oops")
        work = st in ag.WORK and s.get("started") and not s.get("finished")
        elapsed = mmss(time.time() - s["started"]) if work else ""
        detail = s.get("detail") or ""
        if detail == text or st in ("ask", "done", "oops", "greet"):
            detail = ""  # то же самое второй строкой не повторять
        if not big:
            # в капсуле — подробность («Правлю App.tsx»), если она есть: она говорит больше, чем «Правлю…»
            ag.icon(p, who, st, QPointF(r.left() + 26, r.center().y() + 0.5), 14, FG)
            p.setFont(font(13))
            p.setPen(color if call else FG)
            w = r.width() - 52 - (52 if elapsed else 16)
            p.drawText(QRectF(r.left() + 48, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(detail if st in ("read", "edit", "run") and detail else text, font(13), w))
            if elapsed:
                p.setFont(font(13, "Bahnschrift"))
                p.setPen(DIM)
                p.drawText(QRectF(r.right() - 64, r.top(), 50, r.height()), Qt.AlignRight | Qt.AlignVCenter, elapsed)
            return
        # Subtle ambient agent aura behind pixel sprite
        aura = QRadialGradient(QPointF(r.left() + 62, r.center().y()), 74)
        aura.setColorAt(0.0, with_alpha(color, 0.24 if DARK else 0.16))
        aura.setColorAt(1.0, with_alpha(color, 0.0))
        p.fillRect(r, aura)
        # персонаж целиком — с лупой, листком, терминалом (у всех помощников одинаково)
        ag.sprite(p, r.left() + 20, r.top() + 44, 4, st, who=who)
        x, w = r.left() + 124, r.width() - 124 - 20
        # Sleek agent badge pill + elapsed timer
        name_str = ag.NAMES.get(who, who)
        f_badge = font(11, "Segoe UI Semibold")
        bw = QFontMetricsF(f_badge).horizontalAdvance(name_str) + 22
        brect = QRectF(x, r.top() + 12, bw, 20)
        p.setPen(QPen(with_alpha(color, 0.35), 1))
        p.setBrush(with_alpha(color, 0.16 if DARK else 0.18))
        p.drawRoundedRect(brect, 10, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(brect.left() + 9, brect.center().y()), 3.0, 3.0)
        p.setFont(f_badge)
        p.setPen(color.lighter(130) if DARK else color.darker(150))
        p.drawText(brect.adjusted(16, 0, -5, 0), Qt.AlignLeft | Qt.AlignVCenter, name_str)
        if elapsed:
            p.setFont(font(13, "Bahnschrift SemiBold"))
            p.setPen(DIM)
            p.drawText(QRectF(x, r.top() + 13, w, 18), Qt.AlignRight | Qt.AlignVCenter, elapsed)
        p.setFont(font(16))
        p.setPen(color if call else FG)
        p.drawText(QRectF(x, r.top() + 35, w, 24), Qt.AlignLeft | Qt.AlignVCenter, elide(text, font(16), w))
        if detail:
            p.setFont(font(12, "Segoe UI"))
            p.setPen(DIM)
            p.drawText(QRectF(x, r.top() + 58, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(detail, font(12, "Segoe UI"), w))
        # Live Hoversage quota strip for the active AI agent (if available)
        quota = widgets.hoversage_quota(who)
        if quota is not None:
            qy = r.bottom() - 32
            used = quota["used"]
            qc = RED if used >= 95 else ORANGE if used >= 75 else GREEN
            pct_s = f"{round(quota['shown'])}% {'left' if quota['remaining'] else 'used'}"
            qtxt = f"{quota['label']} · {pct_s}" + (f" · {quota['reset']}" if quota["reset"] else "")
            p.setFont(font(10, "Segoe UI Semibold"))
            p.setPen(DIM)
            p.drawText(QRectF(x, qy, w, 13), Qt.AlignLeft | Qt.AlignVCenter, elide(qtxt, font(10, "Segoe UI Semibold"), w))
            qbar = QRectF(x, qy + 15, w, 5.0)
            p.setPen(Qt.NoPen)
            p.setBrush(soft(32))
            p.drawRoundedRect(qbar, 2.5, 2.5)
            frac = max(0.0, min(1.0, quota["shown"] / 100.0))
            if frac > 0:
                fw = max(5.0, qbar.width() * frac)
                qg = QLinearGradient(qbar.left(), 0, qbar.left() + fw, 0)
                qg.setColorAt(0.0, qc.darker(108))
                qg.setColorAt(1.0, qc.lighter(120))
                p.setBrush(qg)
                p.drawRoundedRect(QRectF(qbar.left(), qbar.top(), fw, qbar.height()), 2.5, 2.5)

    # короткие сообщения

    def draw_toast(self, p, r, kind):
        t = self.toast or {}
        cy = r.center().y()
        if kind == "volume":
            vol = self.vol or (0.0, False)
            level, muted = vol
            self.speaker_icon(p, QPointF(r.left() + 22, cy), 0 if muted else level, muted)
            bar = QRectF(r.left() + 46, cy - 3, r.width() - 46 - 56, 6)
            self.buttons["vol"] = bar.adjusted(-6, -12, 6, 12)  # ползунок громкости: клик или перетаскивание
            self.bars["vol"] = bar
            p.setPen(Qt.NoPen)
            p.setBrush(soft(46))
            p.drawRoundedRect(bar, 3, 3)
            if level > 0 and not muted:
                done = QRectF(bar.left(), bar.top(), max(6.0, bar.width() * level), bar.height())
                grad = QLinearGradient(done.topLeft(), done.topRight())
                grad.setColorAt(0, with_alpha(BLUE, 0.85))
                grad.setColorAt(1, FG)
                p.setBrush(grad)
                p.drawRoundedRect(done, 3, 3)
                tip = QPointF(done.right() - 2.0, done.center().y())
                tg = QRadialGradient(tip, 10.0)
                tg.setColorAt(0.0, with_alpha(FG, 0.55))
                tg.setColorAt(1.0, with_alpha(FG, 0.0))
                p.setBrush(tg)
                p.drawEllipse(tip, 10.0, 10.0)
            p.setFont(font(14, "Bahnschrift SemiBold"))
            p.setPen(DIM if muted else FG)
            p.drawText(QRectF(r.right() - 52, r.top(), 38, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                       "—" if muted else f"{round(level * 100)}")
        elif kind == "brightness":  # Laptop display brightness liquid-glass toast (interactive bar)
            pct = max(0, min(100, int(t.get("level", self.brightness_val or 0))))
            level = pct / 100.0
            sun_c = QColor("#fbbf24")
            wash = QRadialGradient(QPointF(r.left() + 26, cy), r.width() * 0.48)
            wash.setColorAt(0.0, with_alpha(sun_c, (0.14 + 0.16 * level) if DARK else 0.16))
            wash.setColorAt(1.0, with_alpha(sun_c, 0.0))
            p.fillRect(r, wash)
            # Dynamic sun glyph (ray length grows smoothly with brightness)
            sc = QPointF(r.left() + 22.0, cy)
            p.setPen(Qt.NoPen)
            p.setBrush(sun_c)
            p.drawEllipse(sc, 4.2, 4.2)
            p.setPen(QPen(sun_c, 1.6, Qt.SolidLine, Qt.RoundCap))
            r_in, r_out = 6.2, 7.2 + 2.6 * level
            for i in range(8):
                a = i * math.pi / 4.0 + level * 0.35
                p.drawLine(QPointF(sc.x() + math.cos(a) * r_in, sc.y() + math.sin(a) * r_in),
                           QPointF(sc.x() + math.cos(a) * r_out, sc.y() + math.sin(a) * r_out))
            bar = QRectF(r.left() + 46, cy - 3, r.width() - 46 - 56, 6)
            self.buttons["bright"] = bar.adjusted(-6, -12, 6, 12)
            self.bars["bright"] = bar
            p.setPen(Qt.NoPen)
            p.setBrush(soft(46))
            p.drawRoundedRect(bar, 3, 3)
            if level > 0:
                done = QRectF(bar.left(), bar.top(), max(6.0, bar.width() * level), bar.height())
                grad = QLinearGradient(done.topLeft(), done.topRight())
                grad.setColorAt(0, sun_c)
                grad.setColorAt(1, QColor("#fef3c7") if DARK else QColor("#d97706"))
                p.setBrush(grad)
                p.drawRoundedRect(done, 3, 3)
                tip = QPointF(done.right() - 2.0, done.center().y())
                tg = QRadialGradient(tip, 10.0)
                tg.setColorAt(0.0, with_alpha(sun_c, 0.58))
                tg.setColorAt(1.0, with_alpha(sun_c, 0.0))
                p.setBrush(tg)
                p.drawEllipse(tip, 10.0, 10.0)
            p.setFont(font(14, "Bahnschrift SemiBold"))
            p.setPen(FG)
            p.drawText(QRectF(r.right() - 52, r.top(), 38, r.height()), Qt.AlignRight | Qt.AlignVCenter, f"{pct}%")
        elif kind == "clip":
            thumb = t.get("thumb")
            if thumb is not None:
                self.cover(p, QRectF(r.left() + 6, r.top() + 6, 24, 24), 7, thumb)
            else:
                self.clip_icon(p, QPointF(r.left() + 20, cy))
            text = t.get("text", "")
            x = r.left() + 42
            p.setFont(font(13))
            p.setPen(FG)
            head = tr("Скопировано") if thumb is None else tr("{} скопирован").format(text) + ("" if text == tr("Снимок экрана") else tr("а"))
            hw = QFontMetricsF(font(13)).horizontalAdvance(head)
            p.drawText(QRectF(x, r.top(), hw + 2, r.height()), Qt.AlignLeft | Qt.AlignVCenter, head)
            if thumb is None and text:
                w = r.right() - 16 - (x + hw + 10)
                p.setFont(font(12, "Segoe UI"))
                p.setPen(DIM)
                p.drawText(QRectF(x + hw + 10, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                           elide(text, font(12, "Segoe UI"), w))
        elif kind == "caps":
            self.caps_icon(p, QPointF(r.left() + 22, cy), self.caps)
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 44, r.top(), 100, r.height()), Qt.AlignLeft | Qt.AlignVCenter, "Caps Lock")
            p.setPen(BLUE if self.caps else DIM)
            p.drawText(QRectF(r.right() - 64, r.top(), 50, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                       tr("вкл") if self.caps else tr("выкл"))
        elif kind == "device":
            self.headphones_icon(p, QPointF(r.left() + 22, cy))
            w = r.width() - 44 - 16
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 44, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(tr("Звук: ") + t.get("name", ""), font(13), w))
        elif kind == "weather":
            self.weather_icon(p, QPointF(r.left() + 22, cy), t.get("precip"), t.get("event") == "stop")
            name = {"rain": tr("Дождь"), "snow": tr("Снег"), "storm": tr("Гроза")}.get(t.get("precip"), tr("Дождь"))
            if t.get("event") == "stop":
                text = tr("{} закончится к {}").format(name, t.get("at", ""))
            elif (t.get("minutes") or 0) <= 75:
                text = tr("{} через {} мин").format(name, max(5, round((t.get("minutes") or 0) / 5) * 5))
            else:
                text = tr("{} около {}").format(name, t.get("at", ""))
            temp = t.get("temp")
            tw = 46 if temp is not None else 0
            w = r.width() - 44 - 14 - tw
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 44, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(text, font(13), w))
            if temp is not None:
                p.setFont(font(13, "Bahnschrift SemiBold"))
                p.setPen(DIM)
                p.drawText(QRectF(r.right() - 14 - tw, r.top(), tw, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                           fmt_temp(temp))
        elif kind == "layout":  # сменили раскладку
            badge = QRectF(r.left() + 10, cy - 11, 42, 22)
            p.setPen(Qt.NoPen)
            p.setBrush(soft(40))
            p.drawRoundedRect(badge, 8, 8)
            p.setFont(font(13, "Bahnschrift SemiBold"))
            p.setPen(FG)
            p.drawText(badge, Qt.AlignCenter, t.get("code", ""))
            p.setFont(font(13))
            w = r.right() - badge.right() - 24
            p.drawText(QRectF(badge.right() + 12, r.top(), w, r.height()),
                       Qt.AlignLeft | Qt.AlignVCenter, elide(t.get("name", ""), font(13), w))
        elif kind == "shot":  # скриншот: крупное превью, клик — открыть
            thumb = t.get("thumb")
            th = r.height() - 20
            tw = min(132.0, th * thumb.width() / max(1, thumb.height())) if thumb is not None else th
            box = QRectF(r.left() + 12, r.top() + 10, tw, th)
            if thumb is not None:
                self.cover(p, box, 12, thumb)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(soft(60), 1))
                p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
            x = box.right() + 14
            w = r.right() - 16 - x
            p.setFont(font(14))
            p.setPen(FG)
            p.drawText(QRectF(x, r.top() + 14, w, 22), Qt.AlignLeft | Qt.AlignVCenter, tr("Снимок экрана"))
            sw, sh = t.get("size", (0, 0))
            p.setFont(font(12, "Bahnschrift SemiBold"))
            p.setPen(DIM)
            p.drawText(QRectF(x, r.top() + 36, w, 18), Qt.AlignLeft | Qt.AlignVCenter, f"{sw} × {sh}")
            p.setFont(font(11, "Segoe UI"))
            p.drawText(QRectF(x, r.top() + 54, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(tr("в буфере · нажми, чтобы открыть"), font(11, "Segoe UI"), w))
        elif kind == "notif":  # уведомление: аватар, имя, текст; справа — от какой программы
            color = QColor(t.get("color", "#8e8e93"))
            wash = QRadialGradient(QPointF(r.left() + 42, cy), r.width() * 0.52)
            wash.setColorAt(0.0, with_alpha(color, 0.22 if DARK else 0.14))
            wash.setColorAt(1.0, with_alpha(color, 0.0))
            p.fillRect(r, wash)
            c = QPointF(r.left() + 36, cy)
            av = t.get("avatar")
            if av is not None:
                clip = QPainterPath()
                clip.addEllipse(c, 22, 22)
                p.save()
                p.setClipPath(clip, Qt.IntersectClip)
                p.drawImage(QRectF(c.x() - 22, c.y() - 22, 44, 44), av)
                p.restore()
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawEllipse(c, 22, 22)
                p.setFont(font(17, "Bahnschrift SemiBold"))
                p.setPen(QColor("#ffffff"))
                p.drawText(QRectF(c.x() - 22, c.y() - 22, 44, 44), Qt.AlignCenter, (t.get("title") or "?")[:1].upper())
            # значок программы — цветная точка на краю аватара
            p.setPen(QPen(QColor(0, 0, 0, 140), 2))
            p.setBrush(color)
            p.drawEllipse(QPointF(c.x() + 16, c.y() + 16), 6, 6)
            x = r.left() + 70
            app = t.get("app", "")
            p.setFont(font(11, "Segoe UI"))
            app = elide(app, p.font(), r.width() * 0.35)
            aw = QFontMetricsF(p.font()).horizontalAdvance(app) + 4
            p.setPen(DIM)
            p.drawText(QRectF(r.right() - 18 - aw, r.top() + 13, aw, 18), Qt.AlignRight | Qt.AlignVCenter, app)
            w = r.right() - 24 - aw - x
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(x, r.top() + 13, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(t.get("title", ""), font(13), w))
            w = r.right() - 18 - x
            p.setFont(font(12, "Segoe UI"))
            p.setPen(DIM)
            p.drawText(QRectF(x, r.top() + 35, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(t.get("text", ""), font(12, "Segoe UI"), w))
        elif kind == "battery":  # Laptop AC / battery liquid-glass toast
            state = t.get("state", "plugged")
            pct = max(0, min(100, int(t.get("percent", 100))))
            plugged = state == "plugged"
            accent = GREEN if plugged else (RED if pct <= 10 else ORANGE if pct <= 20 else BLUE)
            wash = QRadialGradient(QPointF(r.left() + 34, cy), r.width() * 0.52)
            wash.setColorAt(0.0, with_alpha(accent, 0.28 if DARK else 0.16))
            wash.setColorAt(1.0, with_alpha(accent, 0.0))
            p.fillRect(r, wash)
            # Crisp vector battery shell + glowing fill + bolt when charging
            bx, by, bw, bh = r.left() + 14.0, cy - 7.5, 24.0, 15.0
            body = QRectF(bx, by, bw, bh)
            p.setPen(QPen(with_alpha(FG, 0.72), 1.4))
            p.setBrush(soft(26))
            p.drawRoundedRect(body, 4.0, 4.0)
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(FG, 0.65))
            p.drawRoundedRect(QRectF(body.right() + 1.2, cy - 3.0, 2.4, 6.0), 1.1, 1.1)
            inner = body.adjusted(2.4, 2.4, -2.4, -2.4)
            fw = max(2.5, inner.width() * (pct / 100.0)) if pct > 0 else 0.0
            if fw > 0:
                bg_grad = QLinearGradient(inner.left(), 0, inner.left() + fw, 0)
                bg_grad.setColorAt(0.0, accent.darker(108))
                bg_grad.setColorAt(1.0, accent.lighter(118))
                p.setBrush(bg_grad)
                p.drawRoundedRect(QRectF(inner.left(), inner.top(), fw, inner.height()), 2.0, 2.0)
            if plugged:
                bc = body.center()
                bolt = QPainterPath(QPointF(bc.x() + 1.4, bc.y() - 5.2))
                for pt in (QPointF(bc.x() - 3.2, bc.y() + 0.6), QPointF(bc.x() - 0.2, bc.y() + 0.6),
                           QPointF(bc.x() - 1.4, bc.y() + 5.2), QPointF(bc.x() + 3.2, bc.y() - 0.6),
                           QPointF(bc.x() + 0.2, bc.y() - 0.6)):
                    bolt.lineTo(pt)
                bolt.closeSubpath()
                p.setPen(QPen(QColor(0, 0, 0, 140), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(QColor("#ffffff"))
                p.drawPath(bolt)
            # Label + optional remaining time + right percentage
            if plugged:
                title_s = tr("Заряжено") if pct >= 100 else tr("Зарядка")
            elif state == "low":
                title_s = tr("Мало заряда")
            else:
                life = t.get("life_secs")
                if life and life >= 60:
                    mins = life // 60
                    hrs, rem = divmod(mins, 60)
                    rem_s = tr("{} ч {} м").format(hrs, rem) if hrs else tr("{} мин").format(rem)
                    title_s = tr("От батареи · {}").format(rem_s)
                else:
                    title_s = tr("От батареи")
            x = r.left() + 50.0
            w = r.right() - 62.0 - x
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(x, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter, elide(title_s, font(13), w))
            p.setFont(font(14, "Bahnschrift SemiBold"))
            p.setPen(accent.lighter(118) if DARK else accent.darker(155))
            p.drawText(QRectF(r.right() - 58.0, r.top(), 44.0, r.height()), Qt.AlignRight | Qt.AlignVCenter, f"{pct}%")
        elif kind == "quota":  # Hoversage low-quota / rate-limit alert toast
            urgent = t.get("status") == "rate_limited" or t.get("used", 0) >= 95
            accent = RED if urgent else ORANGE
            wash = QRadialGradient(QPointF(r.left() + 34, cy), r.width() * 0.56)
            wash.setColorAt(0.0, with_alpha(accent, 0.26 if DARK else 0.16))
            wash.setColorAt(1.0, with_alpha(accent, 0.0))
            p.fillRect(r, wash)
            self.hoversage_icon(p, QPointF(r.left() + 20, cy), 8.5, accent)
            pct = round(t.get("shown", 0.0))
            badge_txt = f"{pct}% {'left' if t.get('remaining', True) else 'used'}"
            if t.get("reset"):
                badge_txt += f" · {t['reset']}"
            fb = font(11, "Bahnschrift SemiBold")
            bw = min(132.0, QFontMetricsF(fb).horizontalAdvance(badge_txt) + 16.0)
            brect = QRectF(r.right() - 12 - bw, cy - 10, bw, 20)
            p.setPen(QPen(with_alpha(accent, 0.45), 1))
            p.setBrush(with_alpha(accent, 0.18 if DARK else 0.20))
            p.drawRoundedRect(brect, 10, 10)
            p.setFont(fb)
            p.setPen(accent.lighter(128) if DARK else accent.darker(145))
            p.drawText(brect, Qt.AlignCenter, elide(badge_txt, fb, bw - 8))
            name = str(t.get("name") or "Hoversage")
            lbl = str(t.get("label") or "")
            head = f"{name} · {lbl}" if lbl else name
            tx = r.left() + 36
            tw = max(40.0, brect.left() - tx - 10)
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(tx, r.top(), tw, r.height()), Qt.AlignLeft | Qt.AlignVCenter, elide(head, font(13), tw))
        elif kind == "island":  # вернули горячей клавишей
            p.setPen(Qt.NoPen)
            p.setBrush(GREEN)
            p.drawEllipse(QPointF(r.left() + 22, cy), 4.5, 4.5)
            p.setFont(font(13))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 38, r.top(), r.width() - 52, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       tr("Остров включён"))
            p.setFont(font(11, "Segoe UI"))
            p.setPen(DIM)
            p.drawText(QRectF(r.left() + 38, r.top(), r.width() - 54, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                       self.hotkey.title())

    # звонок и «микрофон / камера в работе»

    def on_hung(self, result):
        exe, pressed = result
        self.hanging = 0.0
        if pressed:
            print(f"звонок сброшен: {exe} «{pressed}»", flush=True)
        else:
            # кнопку не нашли (приложение не отдаёт её) — открыть приложение, чтобы сбросить там
            print(f"кнопка сброса в {exe} не найдена — открываю приложение", flush=True)
            call = self.call_state()
            if call and call.get("open"):
                os.startfile(call["open"])
        self.repaint_area()

    def call_now(self):
        """Звонок, который рисуем: идёт — он; только что кончился (капсула ещё уходит) — последний."""
        call = self.call_state()
        if call:
            self._last_call = call
        return call or getattr(self, "_last_call", None)

    def voice_levels(self):
        """Сглаженная громкость: быстро вверх, плавно вниз."""
        them, me = self.sense.them, self.sense.me
        self.lv_them = max(min(1.0, them * 2.2), self.lv_them * 0.78)
        self.lv_me = max(min(1.0, me * 2.2), self.lv_me * 0.78)
        return self.lv_them, self.lv_me

    def voice_bars(self, p, x, cy, level, color, n=4, height=14, bar=3.0):
        """Полоски голоса: тишина — точки, говорят — пляшут в такт громкости."""
        t = time.monotonic()
        p.setPen(Qt.NoPen)
        for i in range(n):
            sp, ph = 7.0 + i * 1.7, i * 1.1
            hgt = 3 + (height - 3) * level * (0.45 + 0.55 * abs(math.sin(t * sp + ph)))
            p.setBrush(color if level > 0.04 else with_alpha(color, 0.45))
            p.drawRoundedRect(QRectF(x + i * (bar + 2.5), cy - hgt / 2, bar, hgt), bar / 2, bar / 2)

    def draw_call(self, p, r, big):
        call = self.call_now()
        if not call:
            return
        color = QColor(call["color"])
        them, me = self.voice_levels()
        sec = max(0, int(time.time() - call["since"]))
        text = f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"
        cy = r.center().y()
        bars = color.lighter(130) if DARK else color
        if not big:
            c = QPointF(r.left() + 20, cy)
            if me > 0.05:  # ты говоришь — вокруг кружка мягкий ободок
                p.setPen(Qt.NoPen)
                p.setBrush(with_alpha(color, 0.35 * me))
                p.drawEllipse(c, 11 + 3.5 * me, 11 + 3.5 * me)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(c, 11, 11)
            self.phone_icon(p, c, QColor("#ffffff"), 0.75)
            p.setFont(font(15, "Bahnschrift SemiBold"))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 40, r.top(), 90, r.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
            self.voice_bars(p, r.right() - 38, cy, them, bars)
            return
        c = QPointF(r.left() + 50, cy)
        wash = QRadialGradient(c, r.width() * 0.56)
        wash.setColorAt(0.0, with_alpha(color, 0.22 if DARK else 0.15))
        wash.setColorAt(1.0, with_alpha(color, 0.0))
        p.fillRect(r, wash)
        if me > 0.05:
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(color, 0.30 * me))
            p.drawEllipse(c, 27 + 7 * me, 27 + 7 * me)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(c, 27, 27)
        self.phone_icon(p, c, QColor("#ffffff"), 1.7)
        p.setFont(font(12, "Segoe UI"))
        p.setPen(DIM)
        p.drawText(QRectF(r.left() + 96, r.top() + 18, 170, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   tr("Звонок · {}").format(call["app"]))
        p.setFont(font(34 if len(text) <= 5 else 28, "Bahnschrift SemiBold"))
        p.setPen(FG)
        p.drawText(QRectF(r.left() + 94, r.top() + 36, 150, 46), Qt.AlignLeft | Qt.AlignVCenter, text)
        # кто говорит: «ты» и «они» — по полоске
        for i, (label, lv) in enumerate(((tr("ты"), me), (tr("они"), them))):
            y = r.top() + 38 + i * 24
            p.setFont(font(11, "Segoe UI"))
            p.setPen(DIM)
            p.drawText(QRectF(r.right() - 172, y - 8, 32, 16), Qt.AlignLeft | Qt.AlignVCenter, label)
            self.voice_bars(p, r.right() - 138, y, lv, bars, n=5, height=16)
        # справа красная «сбросить», левее — «открыть приложение»
        end = QRectF(r.right() - 38 - 19, cy - 19, 38, 38)
        self.buttons["c_end"] = end
        hov_end = self._cursor_pos is not None and end.contains(self._cursor_pos)
        p.setPen(Qt.NoPen)
        busy = time.monotonic() - self.hanging < 4
        if hov_end and not busy:
            p.setBrush(with_alpha(HANGUP, 0.34))
            p.drawEllipse(end.adjusted(-3.5, -3.5, 3.5, 3.5))
        p.setBrush(with_alpha(HANGUP, 0.45) if busy else (HANGUP.lighter(112) if hov_end else HANGUP))
        p.drawEllipse(end)
        self.phone_icon(p, end.center(), QColor("#ffffff"), 0.95, rot=0)
        if call.get("open"):
            rect = QRectF(end.left() - 8 - 34, cy - 17, 34, 34)
            self.buttons["c_open"] = rect
            hov_open = self._cursor_pos is not None and rect.contains(self._cursor_pos)
            p.setPen(Qt.NoPen)
            p.setBrush(soft(54 if hov_open else 34))
            p.drawEllipse(rect)
            m = rect.center()
            p.setPen(QPen(FG, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(m.x() - 4.5, m.y() + 4.5), QPointF(m.x() + 4.5, m.y() - 4.5))  # стрелка — открыть
            p.drawLine(QPointF(m.x() - 1.5, m.y() - 4.5), QPointF(m.x() + 4.5, m.y() - 4.5))
            p.drawLine(QPointF(m.x() + 4.5, m.y() - 4.5), QPointF(m.x() + 4.5, m.y() + 1.5))

    def draw_wpill(self, p, r):
        """Пилюля погоды слева от капсулы: значок и температура."""
        wx = self.wx or {}
        cy = r.center().y()
        kind = wicons.weather_kind(wx.get("code", 3), wx.get("is_day", 1))
        p.drawPixmap(QRectF(r.left() + 7, cy - 11, 22, 22).toRect(), wicons.pixmap(kind, 22))
        p.setFont(font(13, "Bahnschrift SemiBold"))
        p.setPen(FG)
        p.drawText(QRectF(r.left() + 30, r.top(), r.width() - 36, r.height()), Qt.AlignCenter, fmt_temp(wx.get('temp', 0)))

    def draw_weather(self, p, r, big):
        """Погода, когда ничего не происходит. Свёрнута: значок и температура. Раскрыта: сейчас крупно,
        что за погода и где, мин/макс и «ощущается», ниже — следующие 5 часов."""
        wx = getattr(self, "wx", None)
        if not wx:
            return
        kind = wicons.weather_kind(wx.get("code", 3), wx.get("is_day", 1))
        temp = fmt_temp(wx['temp'])
        cy = r.center().y()
        if not big:
            p.drawPixmap(QRectF(r.left() + 10, cy - 12, 24, 24).toRect(), wicons.pixmap(kind, 24))
            p.setFont(font(15, "Bahnschrift SemiBold"))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 38, r.top(), r.width() - 48, r.height()), Qt.AlignCenter, temp)
            return
        # Atmospheric sky wash inside expanded weather card
        code = wx.get("code", 3)
        is_day = wx.get("is_day", 1)
        sky_c = QColor("#60a5fa") if code >= 51 else (QColor("#ffb547") if is_day else QColor("#6366f1"))
        sky = QRadialGradient(QPointF(r.left() + 54, r.top() + 34), r.width() * 0.65)
        sky.setColorAt(0.0, with_alpha(sky_c, 0.24 if DARK else 0.18))
        sky.setColorAt(1.0, with_alpha(sky_c, 0.0))
        p.fillRect(r, sky)
        x0, top = r.left() + 22, r.top() + 11
        p.drawPixmap(QRectF(x0, top + 3, 50, 50).toRect(), wicons.pixmap(kind, 50))
        p.setFont(font(36, "Bahnschrift SemiBold"))
        p.setPen(FG)
        tw = QFontMetricsF(font(36, "Bahnschrift SemiBold")).horizontalAdvance(temp)
        p.drawText(QRectF(x0 + 60, top, tw + 4, 54), Qt.AlignLeft | Qt.AlignVCenter, temp)
        # что за погода и где
        tx = x0 + 60 + tw + 14
        right = r.right() - 22
        p.setFont(font(13))
        p.drawText(QRectF(tx, top + 4, right - tx, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   elide((wx.get("text") or "").capitalize(), font(13), right - tx))
        bits = []
        if wx.get("hi") is not None and wx.get("lo") is not None:
            bits.append(f"↑{fmt_temp(wx['hi'])} ↓{fmt_temp(wx['lo'])}")
        if wx.get("feels") is not None and wx["feels"] != wx["temp"]:
            bits.append(tr("ощущается {}").format(fmt_temp(wx['feels'])))
        line2 = " · ".join(bits) or wx.get("city", "")
        p.setFont(font(11, "Segoe UI"))
        p.setPen(DIM)
        p.drawText(QRectF(tx, top + 24, right - tx, 18), Qt.AlignLeft | Qt.AlignVCenter, elide(line2, font(11, "Segoe UI"), right - tx))
        if bits and wx.get("city"):
            p.drawText(QRectF(tx, top + 41, right - tx, 16), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(wx["city"], font(11, "Segoe UI"), right - tx))
        # следующие часы
        hours = wx.get("hours") or []
        if hours:
            y = r.top() + 82
            strip = QRectF(r.left() + 14, y - 6, r.width() - 28, r.bottom() - 12 - (y - 6))
            p.setPen(QPen(soft(28), 1))
            p.setBrush(soft(16))
            p.drawRoundedRect(strip, 18, 18)
            step = strip.width() / len(hours)
            for i, hh in enumerate(hours):
                slot = QRectF(strip.left() + step * i + 2, strip.top() + 2, step - 4, strip.height() - 4)
                if self._cursor_pos is not None and slot.contains(self._cursor_pos):
                    p.setPen(Qt.NoPen)
                    p.setBrush(soft(26))
                    p.drawRoundedRect(slot, 14, 14)
                cx = strip.left() + step * (i + 0.5)
                p.setFont(font(10, "Segoe UI"))
                p.setPen(DIM)
                p.drawText(QRectF(cx - 30, y, 60, 14), Qt.AlignCenter, hh["t"])
                p.drawPixmap(QRectF(cx - 11, y + 16, 22, 22).toRect(),
                             wicons.pixmap(wicons.weather_kind(hh["code"], hh.get("day", 1)), 22))
                p.setFont(font(12, "Bahnschrift SemiBold"))
                p.setPen(FG)
                p.drawText(QRectF(cx - 30, y + 40, 60, 16), Qt.AlignCenter, fmt_temp(hh['temp']))
                if hh.get("pop"):  # дождь / снег вероятен — синим под температурой
                    p.setFont(font(9, "Segoe UI"))
                    p.setPen(QColor("#5ab8ff"))
                    p.drawText(QRectF(cx - 30, y + 56, 60, 12), Qt.AlignCenter, f"{hh['pop']:.0f}%")

    def hoversage_icon(self, p, c, rad=9.0, ring_col=None):
        """Hoversage target emblem."""
        col = ring_col or QColor("#ef4444")
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(col, 0.24))
        p.drawEllipse(c, rad, rad)
        p.setPen(QPen(col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, rad * 0.62, rad * 0.62)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(c, rad * 0.24, rad * 0.24)

    def draw_hoversage(self, p, r, big):
        """Live Hoversage AI quota HUD inside Dynamic Island."""
        hs = getattr(self, "hs_summary", None)
        if not hs:
            return
        accent = QColor(hs.get("accent") or "#10e88a")
        live = hs.get("live_count", 0)
        tok_s = hs.get("today_text") or "0"
        cy = r.center().y()
        if not big:
            self.hoversage_icon(p, QPointF(r.left() + 20, cy), 8.5)
            p.setFont(font(12, "Segoe UI Semibold"))
            p.setPen(FG)
            p.drawText(QRectF(r.left() + 34, r.top(), 52, r.height()), Qt.AlignLeft | Qt.AlignVCenter, f"{live} live")
            p.setFont(font(12, "Bahnschrift SemiBold"))
            p.setPen(accent.lighter(115) if DARK else accent.darker(150))
            p.drawText(QRectF(r.right() - 62, r.top(), 48, r.height()), Qt.AlignRight | Qt.AlignVCenter, tok_s)
            return
        # Ambient Hoversage aura
        wash = QRadialGradient(QPointF(r.left() + 56, r.top() + 34), r.width() * 0.65)
        wash.setColorAt(0.0, with_alpha(accent, 0.22 if DARK else 0.14))
        wash.setColorAt(1.0, with_alpha(accent, 0.0))
        p.fillRect(r, wash)
        x0, x1 = r.left() + 18.0, r.right() - 18.0
        hy = r.top() + 12.0
        self.hoversage_icon(p, QPointF(x0 + 9, hy + 11), 9.5)
        p.setFont(font(14, "Segoe UI Semibold"))
        p.setPen(FG)
        p.drawText(QRectF(x0 + 25, hy, 90, 22), Qt.AlignLeft | Qt.AlignVCenter, "Hoversage")
        # Live pill
        live_lbl = f"{live} live"
        fl = font(10, "Segoe UI Semibold")
        lw = QFontMetricsF(fl).horizontalAdvance(live_lbl) + 14.0
        lrect = QRectF(x0 + 104, hy + 2, lw, 18.0)
        p.setPen(QPen(with_alpha(accent, 0.38), 1.0))
        p.setBrush(with_alpha(accent, 0.16 if DARK else 0.18))
        p.drawRoundedRect(lrect, 9.0, 9.0)
        p.setFont(fl)
        p.setPen(accent.lighter(120) if DARK else accent.darker(165))
        p.drawText(lrect, Qt.AlignCenter, live_lbl)
        # Open Hoversage button (right) + Today tokens
        open_r = QRectF(x1 - 24, hy - 1, 24, 24)
        self.buttons["hs_open"] = open_r
        hov = self._cursor_pos is not None and open_r.contains(self._cursor_pos)
        p.setPen(Qt.NoPen)
        p.setBrush(soft(52 if hov else 28))
        p.drawRoundedRect(open_r, 8, 8)
        oc = open_r.center()
        p.setPen(QPen(FG if hov else DIM, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(oc.x() - 4, oc.y() + 4), QPointF(oc.x() + 4, oc.y() - 4))
        p.drawPolyline([QPointF(oc.x() - 1, oc.y() - 4), QPointF(oc.x() + 4, oc.y() - 4), QPointF(oc.x() + 4, oc.y() + 1)])
        tok_lbl = f"{tok_s} tok"
        p.setFont(font(11, "Bahnschrift SemiBold"))
        p.setPen(DIM)
        p.drawText(QRectF(lrect.right() + 6, hy, open_r.left() - lrect.right() - 14, 22),
                   Qt.AlignRight | Qt.AlignVCenter, tok_lbl)
        # Subtle header divider
        p.setPen(QPen(soft(26), 1.0))
        p.drawLine(QPointF(x0, hy + 28), QPointF(x1, hy + 28))
        # Top 3 hottest / primary live providers
        provs = hs.get("providers") or []
        if not provs:
            p.setFont(font(12, "Segoe UI"))
            p.setPen(DIM)
            p.drawText(QRectF(x0, hy + 46, x1 - x0, 24), Qt.AlignCenter, tr("Нет активных лимитов"))
            return
        y = hy + 36.0
        row_h = 31.0
        w = x1 - x0
        for pr in provs[:3]:
            used = pr["used"]
            bc = RED if pr["status"] == "rate_limited" or used >= 95.0 else ORANGE if used >= 75.0 else accent
            # Status dot
            dc = QPointF(x0 + 4.5, y + 7.5)
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(bc, 0.30))
            p.drawEllipse(dc, 5.2, 5.2)
            p.setBrush(bc)
            p.drawEllipse(dc, 2.6, 2.6)
            # Name + bar label
            suffix = f" · {pr['label']}" if pr.get("label") else ""
            pct_s = f"{round(pr['shown'])}% {'left' if pr['remaining'] else 'used'}"
            right_s = f"{pct_s} · {pr['reset']}" if pr.get("reset") else pct_s
            fr = font(11, "Bahnschrift SemiBold")
            rw = min(w * 0.48, QFontMetricsF(fr).horizontalAdvance(right_s) + 6)
            p.setFont(font(12, "Segoe UI Semibold"))
            p.setPen(FG)
            p.drawText(QRectF(x0 + 14, y, w - rw - 20, 15), Qt.AlignLeft | Qt.AlignVCenter,
                       elide(pr["name"] + suffix, font(12, "Segoe UI Semibold"), w - rw - 20))
            p.setFont(fr)
            p.setPen(RED if used >= 95.0 else (FG if DARK else bc.darker(155)))
            p.drawText(QRectF(x1 - rw, y, rw, 15), Qt.AlignRight | Qt.AlignVCenter, right_s)
            # Luminous gradient quota bar
            bar = QRectF(x0 + 14, y + 18.0, w - 14, 5.0)
            p.setPen(Qt.NoPen)
            p.setBrush(soft(32))
            p.drawRoundedRect(bar, 2.5, 2.5)
            frac = max(0.0, min(1.0, pr["shown"] / 100.0))
            if frac > 0:
                fw = max(5.0, bar.width() * frac)
                qg = QLinearGradient(bar.left(), 0, bar.left() + fw, 0)
                qg.setColorAt(0.0, bc.darker(108))
                qg.setColorAt(1.0, bc.lighter(122))
                p.setBrush(qg)
                p.drawRoundedRect(QRectF(bar.left(), bar.top(), fw, bar.height()), 2.5, 2.5)
                if fw > 10:
                    p.setBrush(QColor(255, 255, 255, 55))
                    p.drawRoundedRect(QRectF(bar.left() + 2, bar.top() + 0.6, fw - 4, 1.8), 0.9, 0.9)
            y += row_h

    def draw_privacy(self, p, r, big):
        st = self.sense.state
        cam, mic = st.get("cam") or [], st.get("mic") or []
        cy = r.center().y()
        if cam:
            self.cam_icon(p, QPointF(r.left() + 22, cy), CAM)
            what = tr("Камера и микрофон") if mic else tr("Камера")
            who = cam
        else:
            self.mic_icon(p, QPointF(r.left() + 22, cy), MIC)
            what, who = tr("Микрофон"), mic
        text = what + (" · " + ", ".join(who) if who else "")
        w = r.width() - 44 - 16
        p.setFont(font(13))
        p.setPen(FG)
        p.drawText(QRectF(r.left() + 42, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   elide(text, font(13), w))

    def privacy_dot(self, p, pill):
        """Микрофон или камера в работе, а на острове другое — точка слева от капсулы (зелёная — камера)."""
        st = self.sense.state
        if not settings.get("privacy", True) or not (st.get("mic") or st.get("cam")):
            return
        if (self.view and self.view[0] in ("privacy", "call")) or self.primary()[1] in ("privacy", "call"):
            return  # и так видно: сам остров, капля про микрофон или пилюля звонка
        # по середине капсулы: у «линии» она прижата к верху экрана — точка рядом с полоской, а не висит под ней
        # (не выше 7 px, иначе край экрана срезает кружок)
        c = QPointF(pill.left() - 11, max(7.0, pill.center().y()))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawEllipse(c, 6, 6)
        p.setBrush(CAM if st.get("cam") else MIC)
        p.drawEllipse(c, 4, 4)

    # значки — свои, нарисованные кодом

    def phone_icon(self, p, c, color, k=1.0, rot=-135):
        """Трубка: дуга с утолщениями на концах, наклонена, как на кнопке звонка (rot=0 — лежит: «сбросить»)."""
        p.save()
        p.translate(c)
        p.rotate(rot)
        p.scale(k, k)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 3.0, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(QRectF(-6.5, -6.5, 13, 13), 30 * 16, 120 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for sign in (-1, 1):
            p.save()
            p.translate(sign * 5.6, -3.4)
            p.rotate(sign * 60)
            p.drawRoundedRect(QRectF(-2.6, -1.6, 5.2, 4.4), 1.6, 1.6)
            p.restore()
        p.restore()

    def mic_icon(self, p, c, color):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(c.x() - 3.2, c.y() - 8, 6.4, 11), 3.2, 3.2)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(c.x() - 6, c.y() - 6, 12, 11), 200 * 16, 140 * 16)
        p.drawLine(QPointF(c.x(), c.y() + 5), QPointF(c.x(), c.y() + 8))

    def cam_icon(self, p, c, color):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(c.x() - 9, c.y() - 5.5, 12, 11), 3, 3)
        lens = QPainterPath(QPointF(c.x() + 4, c.y() - 1.5))
        lens.lineTo(c.x() + 9, c.y() - 5)
        lens.lineTo(c.x() + 9, c.y() + 5)
        lens.lineTo(c.x() + 4, c.y() + 1.5)
        lens.closeSubpath()
        p.drawPath(lens)


    def speaker_icon(self, p, c, level, muted):
        p.setPen(Qt.NoPen)
        p.setBrush(FG)
        body = QPainterPath(QPointF(c.x() - 8, c.y() - 3))
        body.lineTo(c.x() - 4.5, c.y() - 3)
        body.lineTo(c.x() + 0.5, c.y() - 7.5)
        body.lineTo(c.x() + 0.5, c.y() + 7.5)
        body.lineTo(c.x() - 4.5, c.y() + 3)
        body.lineTo(c.x() - 8, c.y() + 3)
        body.closeSubpath()
        p.drawPath(body)
        p.setBrush(Qt.NoBrush)
        if muted:
            p.setPen(QPen(FG, 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c.x() + 4, c.y() - 3.5), QPointF(c.x() + 11, c.y() + 3.5))
            p.drawLine(QPointF(c.x() + 11, c.y() - 3.5), QPointF(c.x() + 4, c.y() + 3.5))
            return
        for i, rad in enumerate((4.5, 8.5)):
            if level > (0.02 if i == 0 else 0.5):
                p.setPen(QPen(FG, 1.7, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(QRectF(c.x() + 0.5 - rad, c.y() - rad, 2 * rad, 2 * rad), -50 * 16, 100 * 16)

    def clip_icon(self, p, c):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(BLUE, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawRoundedRect(QRectF(c.x() - 6.5, c.y() - 7, 13, 15), 2.5, 2.5)
        p.setBrush(BLUE)
        p.drawRoundedRect(QRectF(c.x() - 3.5, c.y() - 9, 7, 4), 1.5, 1.5)
        p.drawLine(QPointF(c.x() - 3, c.y() + 0.5), QPointF(c.x() - 0.5, c.y() + 3))  # галочка
        p.drawLine(QPointF(c.x() - 0.5, c.y() + 3), QPointF(c.x() + 3.5, c.y() - 2))

    def caps_icon(self, p, c, on):
        color = BLUE if on else FG
        p.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(color if on else Qt.NoBrush)
        arrow = QPainterPath(QPointF(c.x(), c.y() - 8))
        arrow.lineTo(c.x() + 7, c.y() - 1)
        arrow.lineTo(c.x() + 3, c.y() - 1)
        arrow.lineTo(c.x() + 3, c.y() + 3)
        arrow.lineTo(c.x() - 3, c.y() + 3)
        arrow.lineTo(c.x() - 3, c.y() - 1)
        arrow.lineTo(c.x() - 7, c.y() - 1)
        arrow.closeSubpath()
        p.drawPath(arrow)
        p.drawLine(QPointF(c.x() - 3, c.y() + 7), QPointF(c.x() + 3, c.y() + 7))

    def weather_icon(self, p, c, kind, clearing):
        """Облако; под ним капли / снежинки / молния. Осадки кончаются — солнце выглядывает из-за облака."""
        cloud = QPainterPath()
        cloud.setFillRule(Qt.WindingFill)  # иначе там, где круги перекрываются, — дырки
        cloud.addEllipse(QPointF(c.x() - 4, c.y() - 1), 5, 5)
        cloud.addEllipse(QPointF(c.x() + 2.5, c.y() - 3.5), 6.5, 6.5)
        cloud.addRoundedRect(QRectF(c.x() - 9.5, c.y() - 1, 19, 6.5), 3.2, 3.2)
        cloud = cloud.simplified().translated(0, -2 if not clearing else 1)
        p.setPen(Qt.NoPen)
        if clearing:
            p.setBrush(YELLOW)
            p.drawEllipse(QPointF(c.x() + 5, c.y() - 5), 5, 5)
            p.setBrush(FG)
            p.drawPath(cloud)
            return
        p.setBrush(FG)
        p.drawPath(cloud)
        y = c.y() + 7
        if kind == "storm":
            bolt = QPainterPath(QPointF(c.x() + 1, y - 2.5))
            for dx, dy in ((-3.5, 4.5), (-0.5, 4.5), (-2, 8.5), (3, 2.8), (0, 2.8), (1.5, -2.5)):
                bolt.lineTo(c.x() + dx, y + dy - 2.5)
            bolt.closeSubpath()
            p.setBrush(YELLOW)
            p.drawPath(bolt)
        elif kind == "snow":
            p.setBrush(FG)
            for dx, dy in ((-5, 1), (0, 3), (5, 1)):
                p.drawEllipse(QPointF(c.x() + dx, y + dy), 1.6, 1.6)
        else:
            p.setPen(QPen(BLUE, 1.8, Qt.SolidLine, Qt.RoundCap))
            for dx in (-5, 0, 5):
                p.drawLine(QPointF(c.x() + dx + 1, y), QPointF(c.x() + dx - 0.5, y + 4))

    def headphones_icon(self, p, c):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(BLUE, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(c.x() - 8, c.y() - 8, 16, 16), 0, 180 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(BLUE)
        p.drawRoundedRect(QRectF(c.x() - 9, c.y() - 1, 4.5, 8), 2, 2)
        p.drawRoundedRect(QRectF(c.x() + 4.5, c.y() - 1, 4.5, 8), 2, 2)

    # капля второго дела

    def draw_mini(self, p, r, kind):
        c = r.center()
        if kind == "clock":  # время каплей справа: системный 12/24ч формат под ширину капли
            from PySide6.QtCore import QLocale, QTime
            twelve = "AP" in QLocale.system().timeFormat(QLocale.ShortFormat).upper()
            text = QTime.currentTime().toString("h:mm" if twelve else "HH:mm")
            size = 13
            while size > 8:
                p.setFont(font(size, "Bahnschrift SemiBold"))
                if p.fontMetrics().horizontalAdvance(text) <= r.width() - 10:
                    break
                size -= 1
            p.setPen(FG)
            p.drawText(r, Qt.AlignCenter, text)
            return
        if kind == "call" and r.width() > r.height() + 8:  # пилюля справа: кружок с трубкой и время звонка
            call = self.call_now()
            cc = QPointF(r.left() + r.height() / 2, c.y())
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(call["color"]) if call else GREEN)
            p.drawEllipse(cc, 11, 11)
            self.phone_icon(p, cc, QColor("#ffffff"), 0.75)
            if call:
                sec = max(0, int(time.time() - call["since"]))
                text = f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"
                f = font(13 if sec < 3600 else 12, "Bahnschrift SemiBold")
                p.setFont(f)
                p.setPen(FG)
                p.drawText(QRectF(cc.x() + 14, r.top(), r.right() - cc.x() - 20, r.height()),
                           Qt.AlignCenter, text)
            return
        if kind == "newyear":
            self.tree_icon(p, QPointF(c.x(), c.y() + 1), 8)
            return
        if kind == "weather":
            wx = getattr(self, "wx", None) or {}
            p.drawPixmap(QRectF(c.x() - 11, c.y() - 11, 22, 22).toRect(),
                         wicons.pixmap(wicons.weather_kind(wx.get("code", 3), wx.get("is_day", 1)), 22))
            return
        if kind == "music":
            inner = r.adjusted(5, 5, -5, -5)
            clip = QPainterPath()
            clip.addEllipse(inner)
            p.setClipPath(clip, Qt.IntersectClip)
            self.cover(p, inner, inner.width() / 2)
        elif kind == "timer":
            frac, color = self.timer_look()[2:]
            self.ring(p, c, 10.5, 3, frac, color)
        elif kind == "focus":
            frac, color = self.focus_look()[2:]
            self.ring(p, c, 10.5, 3, frac, color)
        elif kind == "call":
            call = self.call_now()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(call["color"]) if call else GREEN)
            p.drawEllipse(c, 11, 11)
            self.phone_icon(p, c, QColor("#ffffff"), 0.75)
        elif kind == "privacy":
            if self.sense.state.get("cam"):
                self.cam_icon(p, QPointF(c.x(), c.y()), CAM)
            else:
                self.mic_icon(p, QPointF(c.x(), c.y() + 0.5), MIC)
        elif kind == "agent":
            ag.icon(p, self.agent[0], self.state_of("agent") or "think", QPointF(c.x(), c.y() + 1), 11, FG)
        elif kind == "hoversage":
            hs = getattr(self, "hs_summary", None) or {}
            rem = max(0.0, min(1.0, hs.get("min_remaining", 100.0) / 100.0))
            col = self.kind_color("hoversage")
            self.ring(p, c, 10.5, 2.6, max(0.08, rem), col)
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(col, 0.30))
            p.drawEllipse(c, 5.0, 5.0)
            p.setBrush(col)
            p.drawEllipse(c, 2.6, 2.6)
