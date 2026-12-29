"""Windows integration checks. Run from the repo with .venv\\Scripts\\python.exe tools\\test_release.py."""
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
WIDGETS, ISLAND = "desktop-widgets", "dynamic-island"


def run():
    assert sys.version_info[:2] == (3, 12)
    assert Path(sys.executable).resolve() == (ROOT / ".venv/Scripts/python.exe").resolve()
    shared = {"applog.py", "skins.py", "lang.py", "ipc.py"}
    for app in (WIDGETS, ISLAND):
        shared.update(p.name for p in (ROOT / app).glob("lang_*.json"))
    for name in shared:
        assert (ROOT / WIDGETS / name).read_bytes() == (ROOT / ISLAND / name).read_bytes(), name
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="checks-", dir=build))
    print("Isolated test files", folder, flush=True)
    # Copy only the versioned app code and assets. Never copy personal app data.
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", WIDGETS, ISLAND], cwd=ROOT)
    for name in tracked.decode().split("\0"):
        if name:
            target = folder / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / name, target)
    cfg = {"app": {"lang": "en"}, "player": {"visible": True, "x": 550, "y": 200},
           "clipboard": {"visible": True, "x": 550, "y": 450}, "clock": {"visible": True, "x": 80, "y": 170},
           "timer": {"end": time.time() + 180}, "notes": {"visible": True, "x": 80, "y": 380}}
    (folder / WIDGETS / "config.json").write_text(json.dumps(cfg))
    (folder / ISLAND / "config.json").write_text('{"always":true,"hotkey":"ctrl+shift+alt+f11"}')
    env = dict(os.environ, APPDATA=str(folder), LOCALAPPDATA=str(folder), PYTHONUTF8="1")
    jobs = [subprocess.Popen([sys.executable, __file__, "child", folder.name],
                             cwd=folder / app, env=env) for app in (WIDGETS, ISLAND)]
    try:
        codes = [job.wait(timeout=45) for job in jobs]
    finally:
        for job in jobs:
            if job.poll() is None:
                job.kill()
                job.wait()
    for app, name in ((WIDGETS, "widgets"), (ISLAND, "island")):
        log = (folder / app / (name + ".log")).read_text(encoding="utf-8")
        errors = [line for line in log.splitlines() if any(k in line for k in
                  ("Traceback", " ERR ", " CRASH ", "чёрн", "QThread: Destroyed", "QObject::", "QPaintDevice:",
                   "QPainter::", "fatal exception", "Fatal Python error"))]
        print(app, len(log.splitlines()), "log lines", len(errors), "errors")
        for line in log.splitlines():
            if "Display capture matched" in line:
                print(line)
        assert not errors, log.splitlines()[-14:]
        assert "CHECKS PASSED" in log
    assert codes == [0, 0], codes
    print("All release checks passed (100%)")


def affinity(w):
    hwnd = int(w.winId())
    mode = ctypes.c_ulong()
    user = ctypes.windll.user32
    assert user.IsWindowVisible(ctypes.c_void_p(hwnd))
    assert user.GetWindowDisplayAffinity(ctypes.c_void_p(hwnd), ctypes.byref(mode))
    return mode.value


def check_display(w):
    # Compare opaque pixels only. Keep the small display crop in memory and never save it.
    import applog
    import numpy as np
    from PySide6.QtGui import QImage

    def rgba(pixmap):
        img = pixmap.toImage().convertToFormat(QImage.Format_RGBA8888)
        return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4).copy()

    w.repaint()
    ctypes.windll.dwmapi.DwmFlush()
    expected = rgba(w.grab())
    capture = rgba(w.screen().grabWindow(0, w.x(), w.y(), w.width(), w.height()))
    h, width = min(expected.shape[0], capture.shape[0]), min(expected.shape[1], capture.shape[1])
    mask = expected[:h, :width, 3] >= 245
    assert mask.sum() > 100
    delta = abs(expected[:h, :width, :3][mask].astype(int) - capture[:h, :width, :3][mask])
    match = (delta.max(axis=1) < 20).mean()
    applog.line(f"Display capture matched {match:.1%} of {mask.sum()} opaque pixels")
    assert match > 0.8


def check_widgets(catalog):
    import main
    import core
    import widgets
    import glass
    import ctypes
    import numpy as np
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest

    # v0.5.0: --tray boot must keep Settings Hub UI deferred and avoid eagerly importing all 39 widgets.
    assert catalog._ui_built is False
    assert len(widgets._loaded) < len(widgets.REGISTRY)
    assert core.stream_mode() and catalog.on_shots.isChecked()
    assert catalog._ui_built is True
    assert all(affinity(w) == 0 for w in catalog.instances.values())
    assert {"player", "clipboard"} <= set(catalog.instances)
    if os.getenv("LIQUID_NO_RUST"):
        assert glass._rust is None
    elif any(Path.cwd().glob("liquid_glass.cp312-*.pyd")):
        assert glass._rust is not None
        assert glass._rust.VERSION == "0.5.0"
        sh_arr = glass._rust.shadow(160, 120, 26.0, 18, True)
        assert sh_arr.shape == (156, 196, 4) and int(sh_arr[..., 3].max()) > 40
        fr_arr, fr_lum = glass._rust.frosted(np.full((24, 64, 3), 120, np.uint8), 3.0, 50.0, 1, True)
        assert fr_arr.shape == (24, 64, 3) and 0.0 <= float(fr_lum) <= 1.0
    sh_img = glass.render_shadow(160, 120, 26, 18, True)
    assert not sh_img.isNull() and sh_img.width() == 196 and sh_img.height() == 156
    # Verify deferred sections build cleanly when opened.
    catalog.show_section("island")
    catalog.show_section("settings")
    catalog.show_section("widgets")
    # Verify Hoversage vector chevron does not trigger DirectWrite's +678 font-file handle spike.
    _hc_fn = ctypes.windll.kernel32.GetProcessHandleCount
    _hc_fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    _h_before, _h_after = ctypes.c_uint32(), ctypes.c_uint32()
    _self_proc = ctypes.windll.kernel32.GetCurrentProcess()
    _hc_fn(_self_proc, ctypes.byref(_h_before))
    _hs_probe = widgets.HoversageWidget()
    _hs_probe.set_dark(True)
    _hs_probe.update_flat()
    assert not _hs_probe.grab().isNull()
    _hc_fn(_self_proc, ctypes.byref(_h_after))
    assert int(_h_after.value) - int(_h_before.value) < 120, (_h_before.value, _h_after.value)
    _hs_probe.close()
    _hs_probe.deleteLater()
    clock = catalog.instances["clock"]
    assert affinity(clock) == 0 and clock.glass_img is not None
    assert clock.isVisible() and not clock.isMinimized()
    assert clock.cfg.get("x") == 80
    assert clock.windowFlags() & Qt.WindowDoesNotAcceptFocus
    assert not catalog.instances["notes"].windowFlags() & Qt.WindowDoesNotAcceptFocus
    assert clock.windowOpacity() == 1
    assert glass.user32.GetWindowLongW(int(clock.winId()), -20) & 0x08000000  # WS_EX_NOACTIVATE
    handle = clock.winId()
    for cls in widgets.ALL:
        catalog.fill_facts(cls, None)
    for cls in (widgets.NotesWidget, widgets.TodoWidget):
        catalog.pick(cls)
        if cls.key not in catalog.instances:
            catalog.toggle(cls)
        catalog.show_where()
        catalog.show_where()
        catalog.toggle(cls)
        assert cls.key not in catalog.instances
        catalog.toggle(cls)
        assert catalog.instances[cls.key].isVisible()
        assert not getattr(catalog.instances[cls.key], "new_spot", False)
    pos = clock.pos()
    for on in (True, False) * 3:
        catalog.set_editing(on)
        clock.move(pos + QPoint(20, 10))
        clock.move(pos)
        assert clock.winId() == handle and affinity(clock) == 0 and clock.windowOpacity() == 1
    assert clock.pos() == pos
    catalog.set_editing(True)
    QTest.qWait(120)  # Let Windows composite the final z-order after rapid mode switches.
    check_display(clock)
    assert clock.grab().save("clock.png")
    catalog.set_editing(False)
    assert not glass.desktop_over(int(handle))
    QTest.mouseClick(clock, Qt.LeftButton, pos=clock.rect().center())
    assert clock.pos() == pos and clock.isVisible()
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent, QPointF

    center = clock.rect().center()
    start = clock.mapToGlobal(center)
    # The asynchronous glass from edit mode may still be at the old position.
    clock.rebuild_now()
    before = clock.glass_img
    QTest.mousePress(clock, Qt.LeftButton, pos=center)
    for dx in (1, 2, 8, 14, 30, 50):
        point = start + QPoint(dx, 0)
        move = QMouseEvent(QEvent.MouseMove, QPointF(clock.mapFromGlobal(point)), QPointF(point),
                           Qt.NoButton, Qt.LeftButton, Qt.AltModifier)
        main.QApplication.sendEvent(clock, move)
        assert clock.pos() == (pos if dx < 5 else pos + QPoint(dx, 0))
        assert clock.isVisible() and clock.winId() == handle and clock.glass_img is not None
    QTest.mouseRelease(clock, Qt.LeftButton, pos=center)
    assert clock._drag is None
    clock.move(pos)
    clock.rebuild_now()
    assert clock.glass_img == before
    for _ in range(5):
        clock.rebuild_now()
        assert clock.glass_img == before
    # Simulate the two Show Desktop transitions without minimizing the user's windows.
    for front in (True, False):
        core.activity.desk_front = front
        clock.sync_topmost()
        assert bool(glass.user32.GetWindowLongW(int(handle), -20) & 8) == front
        assert affinity(clock) == 0
    assert not glass.desktop_over(int(handle))
    hidden = catalog.instances["todo"]
    hidden.hide()
    core.activity.raise_over_desktop()
    assert hidden.isHidden()
    hidden.show()
    clock.move(-10000, -10000)
    clock.keep_on_screen(save=False)
    assert clock.seen_on_screen(clock.card_on_screen())
    clock.move(pos)
    from widgets.folder import FolderView
    from unittest.mock import Mock
    view = FolderView(Mock(**{"items.return_value": [], "dark": False, "cfg": {}}))
    view.open_at(100, 150)
    assert affinity(view) == 0
    catalog.set_on_screenshots(False)
    assert affinity(view) == 0x11
    view.close()
    assert affinity(clock) == 0x11
    catalog.set_on_screenshots(True)
    assert affinity(clock) == 0
    with patch.object(glass, "streaming_app_running", return_value=False):
        catalog.set_streams_auto(True)
        assert affinity(clock) == 0x11
        catalog.set_streams_auto(False)
        assert affinity(clock) == 0
    catalog.setAttribute(Qt.WA_ShowWithoutActivating)
    catalog.told_tray = True
    for _ in range(2):
        catalog.show()
        deadline = time.monotonic() + 2
        while catalog.windowOpacity() < 1 and time.monotonic() < deadline:
            QTest.qWait(30)
        assert catalog.windowOpacity() == 1 and catalog.isVisible(), (catalog.windowOpacity(), catalog.isVisible())
        catalog.close()
        assert catalog.isHidden() and clock.winId() == handle and clock.isVisible()
    original = dict(core.config.section("timer"))
    main.apply_cfg('{"section":"timer","set":{"end":[]}}')
    assert original == core.config.section("timer")
    main.apply_cfg('{"section":"timer","set":{"end":null,"left":45}}')
    assert core.config.section("timer")["left"] == 45
    with patch.object(glass, "wpe_windows", return_value=[(1, (0, 0, 200, 200))]), \
            patch.object(glass, "_grab_window", return_value=main.np.zeros((80, 80, 4))), \
            patch.object(glass, "desk_part", return_value=main.np.zeros((80, 80, 4))):
        assert glass.capture_many_wpe((0, 0, 200, 200), [(0, 0, 80, 80, 80, 80)]) == [None]
    # Hoversage widget: dynamic provider sync + live glass render + screen-share visibility.
    from widgets import hoversage as hs_mod
    sample = {
        "future_ai": {
            "id": "future_ai", "name": "Future AI", "status": "connected", "plan": "Pro",
            "bars": [{"label": "5h Session", "used_percent": 35.0, "window_seconds": 18000,
                      "resets_at": "2099-01-01T00:00:00Z"}],
            "local_tokens": {"today_tokens": 1250000, "week_tokens": 5000000, "month_tokens": 9000000},
            "fetched_at": "2026-12-22T00:00:00Z",
        }
    }
    vm = hs_mod.build_view_model(sample, {"percent_display": "remaining"}, {}, period="today", show_remaining=True)
    assert vm["live_count"] == 1 and vm["providers"][0]["id"] == "future_ai"
    assert vm["total_tokens"] == 1250000 and vm["tools_count"] == 1
    vm_report = hs_mod.build_view_model({"providers": list(sample.values()), "updated_at": "2026-12-22T00:00:00Z"}, {}, {})
    assert vm_report["live_count"] == 1 and vm_report["providers"][0]["name"] == "Future AI"
    malformed = {"providers": [dict(sample["future_ai"], bars=[[], {"used_percent": "bad"}],
                                    local_tokens={"today_tokens": "?"})]}
    vm = hs_mod.build_view_model(malformed, {"hidden_providers": [[], 1]}, {})
    assert not vm["providers"][0]["bars"] and vm["total_tokens"] == 0
    data = Path(os.environ["APPDATA"]) / "Hoversage"
    data.mkdir(exist_ok=True)
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    providers = [dict(sample["future_ai"], id=pid, name=pid.replace("_", " ").title(),
                      fetched_at=now.isoformat(), bars=[
                          {"label": "5h Session", "used_percent": 2, "window_seconds": 18000,
                           "resets_at": (now + timedelta(hours=4)).isoformat()},
                          {"label": "7d Weekly", "used_percent": 22, "window_seconds": 604800,
                           "resets_at": (now + timedelta(days=3, hours=11)).isoformat()}])
                 for pid in reversed(hs_mod.PROVIDER_ORDER[:14])]
    providers[-1]["name"] = "Claude Code"
    providers[-2]["bars"].insert(0, {"label": "Monthly", "used_percent": 100, "detail": "250/250 credits"})
    days = {(now.astimezone().date() - timedelta(days=i)).isoformat(): v
            for i, v in enumerate((120, 210, 65, 810, 82, 2, 63))}
    (data / "daily_tokens.json").write_text(json.dumps({"days": days, "accounts": {"claude": days}}))
    (data / "last_good.json").write_text(json.dumps({"providers": providers}))
    catalog.toggle(widgets.HoversageWidget)
    hs_w = catalog.instances["hoversage"]
    assert hs_w.isVisible() and affinity(hs_w) == 0
    check_hoversage(hs_w, providers)
    main.QApplication.processEvents()
    check_v020_widgets(catalog)
    main.QApplication.processEvents()
    check_v030_widgets(catalog)
    main.QApplication.processEvents()
    check_v040_widgets(catalog)
    main.QApplication.processEvents()
    check_media_rims()
    check_bitmap()
    check_counter_config()
    hs_w = catalog.instances["hoversage"]
    hs_w.toggle_percent_mode()
    hs_w.toggle_show_collapsed()
    catalog.toggle(widgets.HoversageWidget)
    assert "hoversage" not in catalog.instances


def check_v020_widgets(catalog):
    import core
    import page_themes
    import skins
    import widgets
    from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter, QPainterPath

    # New flagship skins + optical helpers (grain, prism gradient, specular rim, theme stage paint).
    assert {"obsidian", "prism", "aurora"} <= set(skins.SKINS)
    assert not skins.grain_pixmap().isNull()
    img = QImage(160, 120, QImage.Format_ARGB32_Premultiplied)
    for sid in ("obsidian", "prism", "aurora", "liquid", "night"):
        skins.apply(sid)
        img.fill(0)
        p = QPainter(img)
        try:
            box = QRectF(16, 16, 128, 88)
            page_themes.paint_glass(p, box, 18, sid, small=False, light=(sid == "liquid"))
            path = QPainterPath()
            path.addRoundedRect(box, 18, 18)
            skins.specular_rim(p, path, box, QPointF(60, 20), 1.0, sid != "liquid")
        finally:
            p.end()
    skins.apply("liquid")

    # Magnetic SnapGuides alignment lines + screen-share affinity guard.
    clock = catalog.instances["clock"]
    player = catalog.instances["player"]
    snap_pos = QPoint(player.x() + 2, player.y() + 180)
    snapped = clock.snap(snap_pos, guides=True)
    assert snapped.x() == player.x()
    guides = core._snap_guides
    assert guides is not None and guides.isVisible() and affinity(guides) == 0
    core.hide_snap_guides()
    assert not guides.isVisible()

    # Smooth hover fade state machine starts cleanly and stops on leave.
    clock.enterEvent(None)
    assert clock._hover_target == 1.0 and clock.hover.isActive()
    clock._hover_last -= 0.05
    clock.hover_tick()
    assert clock._hover_amp > 0.0
    clock.leaveEvent(None)
    clock._hover_amp = 0.0
    clock.hover_tick()
    assert not clock.hover.isActive()

    # Smoke-render upgraded widgets in dark & light modes at 1.0 and 0.75 scale.
    sample_gpu = {"name": "RTX 3070 Laptop GPU", "load": 42.0, "temp": 58.0,
                  "mem": 3480.0, "mem_total": 8192.0, "power": 64.0, "fan": 38.0, "vendor": "nvidia"}
    with patch.object(widgets.gpu, "query", return_value=sample_gpu):
        for cls in (widgets.GpuWidget, widgets.ProcessesWidget, widgets.SystemWidget,
                    widgets.SunWidget, widgets.MoonWidget, widgets.CountdownWidget, widgets.TimerWidget):
            w = cls()
            w.preview = True
            w.keep_bottom = False
            if cls is widgets.GpuWidget:
                w.data = sample_gpu
                w._history.extend([22, 31, 45, 38, 42])
            for dark in (True, False):
                w.dark = dark
                for sc in (1.0, 0.75):
                    w.set_scale(sc)
                    assert not w.grab().isNull()
            w.close()
            w.deleteLater()
    assert not catalog.instances["player"].grab().isNull()


def check_v030_widgets(catalog):
    import core
    import page_island
    import skins
    import widgets
    from widgets import weather as wx_mod
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QImage, QPainter

    # Temperature formatting matches Dynamic Island in English (no leading '+' for positive values).
    assert wx_mod.fmt_temp(29) == "29°" and wx_mod.fmt_temp(-4) == "-4°" and wx_mod.fmt_temp(0) == "0°"

    # Desktop Layout Presets (save / apply / delete) + Zen Mode (hide all / restore).
    before_keys = set(catalog.instances.keys())
    before_skin = skins.current_id()
    assert catalog.save_layout("Coding")
    assert "Coding" in catalog.layouts_dict()
    assert catalog.toggle_zen() is True
    assert catalog.zen_active() and not catalog.instances
    assert catalog.toggle_zen() is False
    assert not catalog.zen_active() and set(catalog.instances.keys()) == before_keys

    core.set_skin("aurora")
    assert skins.current_id() == "aurora"
    catalog.toggle(widgets.ClockWidget)
    assert "clock" not in catalog.instances
    assert catalog.apply_layout("Coding") is True
    assert skins.current_id() == before_skin and set(catalog.instances.keys()) == before_keys
    assert all(affinity(w) == 0 for w in catalog.instances.values())
    assert catalog.delete_layout("Coding") is True and "Coding" not in catalog.layouts_dict()

    # VolumeWidget jelly_busy bug fix + Round-2 upgraded widget smoke renders (dark + light).
    for cls in (widgets.VolumeWidget, widgets.WaterWidget, widgets.FocusWidget, widgets.StopwatchWidget,
                widgets.BreatheWidget, widgets.AnalogClockWidget, widgets.NetworkWidget, widgets.PingWidget,
                widgets.CalendarWidget, widgets.HabitsWidget, widgets.ProgressWidget):
        w = cls()
        w.preview = True
        w.keep_bottom = False
        if cls is widgets.VolumeWidget:
            assert not w.jelly_busy()
            w.sliding = True
            assert w.jelly_busy()
            w.sliding = False
            w.value, w.muted = 0.68, False
            w._hovered = "track"
        elif cls is widgets.BreatheWidget:
            w.started = time.time() - 2.0
            w._hover_btn = True
        elif cls is widgets.StopwatchWidget:
            w.cfg["laps"] = [12.4, 28.9]
            w._hovered = "main"
        elif cls is widgets.NetworkWidget:
            w.down.append(1_800_000.0)
            w.up.append(620_000.0)
        elif cls is widgets.PingWidget:
            w.last = [18.0, 24.0, 62.0]
            w.history.extend([22.0, 19.0, 25.0, 18.0])
        elif cls is widgets.WaterWidget:
            w._hovered = "plus"
        elif cls is widgets.FocusWidget:
            w._hov = True
        elif cls is widgets.CalendarWidget:
            w.offset = 1
            w._hover_head = True
        for dark in (True, False):
            w.dark = dark
            assert not w.grab().isNull()
        w.close()
        w.deleteLater()

    # Island settings live preview for Hoversage drop and Quota alerts.
    scene = page_island.IslandScene()
    scene.resize(620, 300)
    img = QImage(620, 300, QImage.Format_ARGB32_Premultiplied)
    for key in ("hoversage_drop", "quota_alerts"):
        scene.set(key=key, shown=True, item_on=True)
        for dark in (True, False):
            img.fill(0)
            p = QPainter(img)
            try:
                scene.paint_content(p, QRectF(0, 0, 620, 300), dark)
            finally:
                p.end()
    scene.deleteLater()


def check_v040_widgets(catalog):
    import core
    import main
    import sections
    import skins
    import widgets
    from lang import tr
    from widgets import air as air_mod, sun as sun_mod, tz as tz_mod, weather as wx_mod, worldclock as wc_mod
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QLabel

    # 1. Unified app branding, no Support the author button, standardized fill_options.
    assert catalog.windowTitle() == "Liquid Desktop Scoob"
    for btn in catalog.findChildren(QAbstractButton):
        assert tr("Поддержать автора") not in (getattr(btn, "label", "") or btn.text())
    # Every widget gets Size and Glass controls in fill_options even before spawning.
    catalog.fill_options(widgets.SystemWidget, None)
    opt_labels = [lab.text() for lab in catalog.opts_lay.parentWidget().findChildren(QLabel)]
    assert tr("Вид") in opt_labels and tr("Размер") in opt_labels and tr("Стекло") in opt_labels
    # Skin naming parity (no duplicate "Frost") and menu naming parity (Shape != Workspaces).
    skin_names = [s["name"] for s in skins.SKINS.values()]
    assert len(skin_names) == len(set(skin_names)), skin_names
    assert tr("Вид") != tr("Раскладки")

    # 2. Standardized right-click menu + opaque QMenu + sizing on System, Clock, Weather, Notes, Todo, Sun.
    for cls in (widgets.SystemWidget, widgets.ProcessesWidget, widgets.ClockWidget,
                widgets.WeatherWidget, widgets.NotesWidget, widgets.TodoWidget, widgets.SunWidget):
        w = cls()
        w.dark = True
        menu = w.build_context_menu()
        assert not menu.testAttribute(Qt.WA_TranslucentBackground)
        assert "background-color:" in menu.styleSheet()
        titles = [a.text() for a in menu.actions() if not a.isSeparator()]
        for required in (tr("Размер"), tr("Стекло"), tr("Тема"), tr("Раскладки"), tr("Настройки…"), tr("Скрыть")):
            assert required in titles, (cls.key, required, titles)
        if len(getattr(cls, "SHAPES", {}) or {}) >= 2:
            assert tr("Вид") in titles, (cls.key, titles)
        if cls in (widgets.WeatherWidget, widgets.SunWidget):
            assert tr("Город или село…") in titles and tr("Определить место") in titles, (cls.key, titles)
        assert w.resizable() and w.base is not None
        base_w, base_h = w.base
        w.set_scale(0.75)
        assert abs(w.width() - round(base_w * 0.75)) <= 2 and abs(w.height() - round(base_h * 0.75)) <= 2
        w.set_scale(1.3)
        assert abs(w.width() - round(base_w * 1.3)) <= 2
        w.set_scale(1.0)
        if cls is widgets.SystemWidget:
            w.set_shape("compact")
            assert set(w.visible_rows().keys()) == {tr("ЦП"), tr("Память")}
            w.set_shape("full")
        elif cls is widgets.WeatherWidget:
            w.set_shape("compact")
            assert w.details_box.isHidden()
            w.set_shape("full")
            assert not w.details_box.isHidden()
        assert not w.grab().isNull()
        menu.deleteLater()
        w.close()
        w.deleteLater()

    # 3. Location auto-detection (no hardcoded Moscow) & neutral world clock defaults.
    assert "Москва" not in wc_mod.DEFAULT and "Манила" in tz_mod.ZONES
    wx_mod._GEO_CACHE["at"] = 0.0
    wx_mod._GEO_CACHE["place"] = None
    with patch.object(wx_mod, "get_json", side_effect=[
        OSError("timeout"),
        {"success": True, "city": "Cebu City", "latitude": 10.3157, "longitude": 123.8854,
         "region": "Central Visayas", "country": "Philippines"},
    ]):
        det = wx_mod.detect_location(force=True)
        assert det and det["city"] == "Cebu City" and abs(det["lat"] - 10.3157) < 1e-4
    with patch.object(wx_mod, "get_json", side_effect=OSError("offline")):
        wx_mod._GEO_CACHE["at"] = 0.0
        wx_mod._GEO_CACHE["place"] = None
        assert wx_mod.resolve_place({}) is None
        err_sun = sun_mod.fetch_sun({})
        assert "error" in err_sun and "Москва" not in str(err_sun) and "Moscow" not in str(err_sun)

    # 4. Dynamic Island Hoversage defaults are OFF in Settings Hub too.
    assert sections.SHOW_DEFAULTS["hoversage_drop"] is False
    assert sections.SHOW_DEFAULTS["quota_alerts"] is False

    # 5. Unified startup controls: both / widgets-only / island-only / neither (mocked, never touches host startup).
    state = {"w": False, "i": False}
    with patch.object(main, "autostart_enabled", side_effect=lambda: state["w"]), \
            patch.object(main, "set_autostart", side_effect=lambda on: state.__setitem__("w", bool(on))), \
            patch.object(sections, "island_dir", return_value="fake_island"), \
            patch.object(sections, "island_autostart", side_effect=lambda f: state["i"]), \
            patch.object(sections, "set_island_autostart", side_effect=lambda f, on: state.__setitem__("i", bool(on))):
        catalog.set_startup_both(True)
        assert state == {"w": True, "i": True} and catalog.autostart_both.isChecked()
        catalog.set_startup_island(False)
        assert state == {"w": True, "i": False} and not catalog.autostart_both.isChecked() and catalog.autostart_widgets.isChecked()
        catalog.set_startup_widgets(False)
        catalog.set_startup_island(True)
        assert state == {"w": False, "i": True} and not catalog.autostart_both.isChecked() and catalog.autostart_island.isChecked()
        catalog.set_startup_both(False)
        assert state == {"w": False, "i": False} and not catalog.autostart_both.isChecked()

    # 6. v0.6.0: XamlWindow false fullscreen fix, Zen hotkey parser, OS recovery, Active filter, Round-3 widgets.
    import glass
    assert "XamlWindow" in glass.SHELL_CLASSES and glass.TASKBAR_CREATED_MSG > 0
    assert glass.parse_hotkey("ctrl+alt+w") is not None and glass.parse_hotkey("bad+key") is None
    assert glass.parse_hotkey("") is None
    catalog.apply_zen_hotkey("")
    assert catalog.zen_hotkey == ""
    catalog.recover_display()
    catalog.list_filter.set_quiet("on")
    catalog.filter_list("")
    assert not catalog.rows["clock"].isHidden() and catalog.rows["dice"].isHidden()
    catalog.list_filter.set_quiet("all")
    catalog.filter_list("")
    assert not catalog.rows["dice"].isHidden()
    from widgets import currency as w_cur, clipboard as w_clip, air as w_air, worldclock as w_wc
    assert "PHP" in w_cur.BASES and "PHP" in w_cur.WATCH["USD"] and "USD" in w_cur.WATCH["PHP"]
    w_clip.History.items = [("hello liquid 0.6.0", time.time())]
    for cls in (w_clip.ClipboardWidget, w_air.AirWidget, w_wc.WorldClockWidget, w_cur.CurrencyWidget):
        inst = cls()
        if cls is w_air.AirWidget:
            inst.data = {"european_aqi": 28, "pm2_5": 8.4, "pm10": 14.2, "nitrogen_dioxide": 9.1}
        elif cls is w_cur.CurrencyWidget:
            inst.cfg["base"] = "PHP"
            inst.cfg.setdefault("history", {})["PHP"] = {
                "day": "2026-12-29",
                "now": {"USD": 58.12, "EUR": 61.40, "GBP": 73.25, "JPY": 0.38},
                "prev": {"USD": 57.90, "EUR": 61.80, "GBP": 73.25, "JPY": 0.37},
            }
        assert not inst.grab().isNull()
        inst.deleteLater()
    w_clip.History.items = []

    # 7. v0.7.0: Battery widget, Setup Export/Import (API-key strip + roundtrip), NOAA backoff, Round-4 widgets.
    main.QApplication.processEvents()
    assert "battery" in widgets.BY_KEY
    from widgets import battery as w_bat, calc as w_calc, quick as w_quick, tools as w_tools, dice as w_dice
    bat_w = w_bat.BatteryWidget()
    for p_state in (
        {"has_battery": True, "plugged": True, "charging": True, "percent": 76, "saver": False, "life_secs": None},
        {"has_battery": True, "plugged": False, "charging": False, "percent": 42, "saver": True, "life_secs": 8100},
        {"has_battery": False, "plugged": True, "charging": False, "percent": 100, "saver": False, "life_secs": None},
    ):
        bat_w.power = p_state
        bat_w.history.append(p_state["percent"])
        for sh in ("full", "ring"):
            bat_w.set_shape(sh)
            assert not bat_w.grab().isNull()
    bat_w.deleteLater()
    for cls in (w_calc.CalcWidget, w_quick.QuickWidget, w_tools.ToolsWidget, w_dice.DiceWidget):
        inst = cls()
        if cls is w_calc.CalcWidget:
            for ch in ("4", "2", "+", "8", "="):
                inst.calc.press(ch)
            assert inst.calc.screen == "50"
            assert not inst.grab().isNull()
            assert inst.click(inst.screen_rect.center())
        else:
            assert not inst.grab().isNull()
        inst.deleteLater()
    # Backup payload strips secrets & validates cleanly
    core.config.section("weather")["yandex_key"] = "SECRET_TEST_KEY"
    payload = catalog.build_backup_payload()
    assert payload["format"] == "liquid-desktop-scoob-backup"
    assert "yandex_key" not in payload["widgets"].get("weather", {})
    try:
        catalog.apply_backup_payload({"format": "wrong"})
        assert False, "expected ValueError"
    except ValueError:
        pass
    assert catalog.apply_backup_payload(payload) is True
    assert core.config.section("weather").get("yandex_key") == "SECRET_TEST_KEY"
    core.config.section("weather").pop("yandex_key", None)
    # NOAA exponential backoff
    from widgets import weather as w_wx
    w_wx._station_off, w_wx._station_fails = 0.0, 0
    with patch.object(w_wx, "get_json", side_effect=TimeoutError("timeout")):
        assert w_wx.fetch_station(14.6, 121.0) is None
        assert w_wx._station_fails == 1 and w_wx._station_off > time.time() + 1500
    w_wx._station_off, w_wx._station_fails = 0.0, 0


def check_hoversage(w, providers):
    import core
    import skins
    from widgets import hoversage as hs
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from unittest.mock import Mock

    assert [p["id"] for p in w._view["providers"]] == list(hs.PROVIDER_ORDER[:14])
    assert w.card().size().toTuple() == core.grid(2, 4)
    w._hs_version = "v0.22.1"
    w.rebuild_now()
    assert w.glass_img is not None and affinity(w) == 0
    # An old in-flight result must not suppress a new theme over the same pixels.
    w.cfg["theme"] = "light" if w.dark else "dark"
    w.rebuild_now()
    assert w.dark == (w.cfg["theme"] == "dark")
    for dark in (True, False):
        w.set_theme("dark" if dark else "light")
        w.rebuild_now()
        assert bool(w.dark) == dark
        pal = hs.hs_palette({}, dark)
        assert 0 < pal["card"].alpha() < 255 and 0 < pal["border"].alpha() < 255
        for skin in skins.SKINS:
            skins.apply(skin)
            frame = w.grab()
            assert not frame.isNull()
            layer = w._layer_pix.toImage()
            d = layer.devicePixelRatio() * w.scale()
            card = w.card()
            # No content over the glass corners, rim, or empty header.
            for x, y in ((5, 5), (9, 6), (1, 90), (card.width() - 6, card.height() - 6), (90, 4)):
                assert layer.pixelColor(round((card.x() + x) * d), round((card.y() + y) * d)).alpha() == 0
            alpha = layer.pixelColor(round((card.x() + 28) * d), round((card.y() + 90) * d)).alpha()
            assert 0 < alpha < 255
            # Fourth segment includes all other tools, so no empty tail.
            tail = layer.pixelColor(round((card.x() + 300) * d), round((card.y() + 112.5) * d))
            assert tail.alpha() > 230
            if skin == "liquid":
                assert frame.save(f"hoversage-{w.cfg['theme']}.png")
    skins.apply("liquid")
    for shape, dims in (("compact", (2, 3)), ("wide", (3, 4)), ("default", (2, 4))):
        w.set_shape(shape)
        w.rebuild_now()
        assert w.card().size().toTuple() == core.grid(*dims) and not w.grab().isNull()
        assert w._hit_open.right() == w.card().x() + w.card().width() - 18
    w.set_scale(0.9)
    w.grab()
    assert w._hit_cards and w._max_scroll > 0
    wheel = Mock()
    wheel.pixelDelta.return_value = QPoint(0, -72)
    wheel.angleDelta.return_value = QPoint()
    w.wheelEvent(wheel)
    w.grab()
    assert abs(w._scroll - 80) < 0.01 and not w._hit_periods
    wheel.pixelDelta.return_value = QPoint()
    wheel.angleDelta.return_value = QPoint(0, -120)
    w.wheelEvent(wheel)
    w.wheelEvent(wheel)
    deadline = time.monotonic() + 0.6
    while w._wheel.state() == hs.QVariantAnimation.Running and time.monotonic() < deadline:
        QTest.qWait(30)
    assert abs(w._scroll - 184) < 0.01, w._scroll
    w._scroll_to(0)
    before = w.grab().toImage()
    newer = [dict(p, bars=[dict(bar, used_percent=99) for bar in p["bars"]]) for p in providers]
    w._on_refresh_done({"providers": newer})
    assert w._view["providers"][0]["bars"][0]["used_percent"] == 99
    assert w.grab().toImage() != before
    w._on_refresh_done({"providers": providers, "updated_at": "2000-01-01T00:00:00Z"})
    assert w._view["providers"][0]["bars"][0]["used_percent"] == 99
    w._on_version(("obsolete", (1, 2), "v0"))
    assert w._hs_version == "v0.22.1"
    with patch.object(hs, "_file_sig", return_value=(7, 8)), patch.object(hs, "_read_json", return_value=None):
        assert not w._load_files()
        assert w._file_sigs["last_good.json"] != (7, 8)
    w.toggle_show_collapsed()
    w.grab()
    key, rect = w._hit_cards[0]
    assert w.click(rect.center()) and key not in w._local_collapsed and not w.cfg["compact"]
    w.preview = True
    with patch.object(w, "_check_binary_version") as check:
        w._start_sync()
        check.assert_not_called()
    w.preview = False


def check_media_rims():
    import core
    import widgets
    from PySide6.QtGui import QPixmap, QColor
    from unittest.mock import Mock

    source = QPixmap(180, 180)
    source.fill(QColor("red"))
    for cls in (widgets.PhotoWidget, widgets.GifWidget):
        w = cls()
        if cls is widgets.PhotoWidget:
            w.current = lambda *_: source.toImage()
        else:
            w.movie = Mock(**{"currentPixmap.return_value": source})
        w.slide = -50
        # Never retain the active QPainter beyond paintEvent.
        rims = []
        def record_rim(painter, rect):
            rims.append(rect.toRect())
            core.DesktopWidget._rim(w, painter, rect)

        with patch.object(core.DesktopWidget, "paintEvent"), patch.object(w, "_rim", record_rim):
            frame = w.grab().toImage()
            assert rims == [w.card()]
            d = frame.devicePixelRatio()
            assert frame.pixelColor(round((w.card().x() - 6) * d), round(w.card().center().y() * d)).alpha() == 0
        w.deleteLater()


def check_bitmap():
    import glass
    from PySide6.QtGui import QImage
    from unittest.mock import Mock

    pin = glass.Pin()
    img = QImage(16, 16, QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    gdi = Mock()
    gdi.CreateDIBSection.return_value = None
    with patch.object(pin, "ensure", return_value=True), patch.object(glass, "gdi32", gdi), \
            patch.object(glass, "user32", Mock()), patch.object(ctypes, "memmove") as copy:
        pin.show(img, 0, 0)
        copy.assert_not_called()
        gdi.DeleteDC.assert_called_once()
        assert pin.last is None and pin.size is None


def check_counter_config():
    import ipc
    data = {"timer": {"duration": 0, "left": 0, "end": []},
            "focus": {"mode": {}, "preset": [], "done": {"count": -1}, "left": float("nan")}}
    ipc.clean_counters(data)
    assert data == {"timer": {"left": 0}, "focus": {}}


def check_island(w):
    import numpy as np
    import screen
    import bridge
    from PySide6.QtTest import QTest
    from unittest.mock import Mock
    import lang
    assert lang.choose_language([], "en") == "en" and lang.choose_language("uk", "en") == "uk"
    fake = Mock()
    fake.GetForegroundWindow.return_value = 123
    fake.IsWindowVisible.return_value = True
    fake.IsIconic.return_value = False
    fake.IsZoomed.return_value = False
    rect = (0, 0, 1920, 1080)
    with patch.object(screen, "user32", fake), patch.object(screen, "window_rect", return_value=(rect, rect)):
        fake.GetWindowLongW.return_value = 0x80020
        assert screen.fullscreen_monitor() is None
        fake.GetWindowLongW.return_value = 0
        assert screen.fullscreen_monitor() == rect
    deadline = time.monotonic() + 3
    while (not w.isVisible() or w.bg is None or w.alpha.x < 0.99) and time.monotonic() < deadline:
        QTest.qWait(50)
    assert w.isVisible(), ("fullscreen", w.full_screen(), "enabled", w.enabled())
    assert w.look["shots"] and affinity(w) == 0
    assert w.bg is not None
    check_display(w)
    black = np.zeros((6, 10, 3), np.uint8)
    with patch.object(screen, "_windows_under", return_value=[(1, (0, 0, 60, 36))]), \
            patch.object(screen, "_print_small", return_value=(black, (0, 0, 60, 36))), \
            patch.object(screen, "_wpe_small", return_value=black), \
            patch.object(screen, "_desk_small", return_value=black):
        out = screen.wallpaper_small(0, 0, 60, 36, 10, 6)
        assert np.array_equal(screen.under_small(0, 0, 60, 36, 10, 6), out)
    from island import Island
    fake = Mock(bg_gen=2, bg_again=False, look=w.look, bg=w.bg)
    Island.on_bg(fake, (1, w.look, (None, 0)))
    assert fake.bg is w.bg
    fake.hide.assert_not_called()
    handle = w.winId()
    with patch.object(screen, "under_small", return_value=black):
        for _ in range(12):
            image, lum = screen.frosted(0, 0, 60, 36)
            assert not image.isNull() and lum == 0 and w.winId() == handle
    bridge.settings.data["on_streams"] = False
    w.refresh_look()
    assert affinity(w) == 0x11
    bridge.settings.data["on_streams"] = True
    w.refresh_look()
    assert affinity(w) == 0
    check_cluster(w)
    check_bridge()


def check_bridge():
    import bridge
    import ipc
    client = bridge.Widgets()
    client.config_path = "fixture.json"
    fixture = Path(client.config_path)
    fixture.write_text('{"timer":{"left":72},"other":42}')
    with patch.object(ipc, "alive", return_value=False), patch.object(bridge, "replace_retry", return_value=False):
        client.patch("timer", {"left": 12})
        assert client.section("timer")["left"] == 72
    with patch.object(ipc, "alive", return_value=True), patch.object(ipc, "send") as send:
        client.patch("timer", {"left": 43})
        send.assert_called_once()
        assert client.section("timer")["left"] == 43
    assert json.loads(fixture.read_text())["timer"]["left"] == 72
    client.now_checked, client.now_data = time.monotonic(), ["bad"]
    assert client.weather_now() is None
    # Hoversage quota & summary bridge parsing: valid, aliased, hottest sorting, alerts, hidden, malformed.
    hs_dir = Path(os.environ["APPDATA"]) / "Hoversage"
    hs_dir.mkdir(exist_ok=True)
    (hs_dir / "config.json").write_text(json.dumps({
        "percent_display": "remaining", "accent": "sage", "hidden_providers": ["hidden_ai"]
    }))
    (hs_dir / "daily_tokens.json").write_text(json.dumps({"days": {time.strftime("%Y-%m-%d"): 12_500_000}}))
    (hs_dir / "last_good.json").write_text(json.dumps({
        "providers": [
            {"id": "claude", "name": "Claude Code", "status": "connected",
             "local_tokens": {"today_tokens": 5_400_000},
             "bars": [{"label": "5h Session", "used_percent": 32.0, "resets_at": "2099-01-01T00:00:00Z"}]},
            {"id": "codex_me", "name": "Codex ME", "status": "connected",
             "local_tokens": {"today_tokens": 2_100_000},
             "bars": [{"label": "5h Session", "used_percent": 92.0, "resets_at": "2099-01-01T01:00:00Z"}]},
            {"id": "antigravity", "name": "Antigravity", "status": "rate_limited",
             "bars": [{"label": "Session", "used_percent": 100.0, "resets_at": "2099-01-01T02:00:00Z"}]},
            {"id": "hidden_ai", "name": "Hidden", "status": "connected",
             "bars": [{"label": "5h", "used_percent": 99.0}]},
        ]
    }))
    client._hs_checked = -1e9
    client._hs_sig = None
    q_claude = client.hoversage_quota("claude")
    assert q_claude is not None and q_claude["used"] == 32.0 and q_claude["shown"] == 68.0 and q_claude["remaining"]
    q_codex = client.hoversage_quota("codex")
    assert q_codex is not None and q_codex["used"] == 92.0
    assert client.hoversage_quota("unknown_agent") is None
    summary = client.hoversage_summary()
    assert summary is not None and summary["live_count"] == 3 and summary["today_tokens"] == 7_500_000
    assert summary["today_text"] == "7.5M" and summary["accent"] == "#10e88a"
    assert [p["id"] for p in summary["providers"]] == ["antigravity", "codex_me", "claude"]
    assert len(summary["alerts"]) == 2
    (hs_dir / "last_good.json").write_text("{broken json")
    client._hs_checked = -1e9
    client._hs_sig = None
    assert client.hoversage_quota("claude") is None
    assert client.hoversage_summary() is None
    (hs_dir / "last_good.json").unlink(missing_ok=True)
    (hs_dir / "daily_tokens.json").unlink(missing_ok=True)


def check_cluster(w):
    import island as di
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtTest import QTest
    from unittest.mock import Mock

    screen = w.screen().geometry()
    midpoint = screen.x() + screen.width() / 2
    monitor = Mock()
    monitor.geometry.return_value = QRectF(-1920, -120, 1280, 720)
    fake = Mock(_monitor=monitor)
    fake.x.return_value, fake.y.return_value = -1830, -120
    fake.devicePixelRatioF.return_value = 1.5
    fake.width.return_value, fake.height.return_value = 1100, 200
    assert di.Island.capture_rect(fake) == (-1785, -120, 1650, 300)

    def centered(shapes):
        pill, right, path, left, third, blob = shapes
        bounds = QRectF(pill)
        for rect in (left, right, third, blob):
            if not rect.isEmpty():
                bounds = bounds.united(rect)
        assert abs(w.x() + bounds.center().x() - midpoint) < 0.001, bounds
        assert abs(path.boundingRect().center().x() - bounds.center().x()) < 0.01, bounds
        assert QRectF(w.rect()).contains(path.boundingRect())

    call = {"app": "Call", "color": "#5568ff", "since": time.time() - 662}
    music = {"title": "Track", "artist": "Artist", "duration": 210, "position": 42,
             "playing": False, "read": time.monotonic(), "source": ""}
    wx = {"temp": 26, "code": 1, "city": "City"}
    with patch.dict(di.settings.data, follow_widgets=False, look={"blur": [], "haze": {}, "fill": "?"}, font_scale=[]):
        w.refresh_look()
        assert w.look["blur"] == di.LOOK_DEFAULT["blur"]
    w.refresh_look()
    with patch.dict(di.settings.data, privacy=False, line=False), patch.object(w, "call_now", return_value=call), \
            patch.object(w, "music", music), patch.object(w, "agent", ("claude", "think", {})), \
            patch.object(w, "go_vsync"), patch.object(w, "poll"):
        w.swap = w.pinned = w.peek_kind = w.toast = None
        w.hover = False
        w.peek_until = w.mini_until = 0

        def settle(kinds, weather=False, expand=False):
            states = {"timer": "run", "focus": "work", "agent": "think", "music": "pause", "toast": "notif"}
            w.items = [(kind, states.get(kind, "on")) for kind in kinds]
            w.wx, w.hover = wx if weather else None, expand
            w.retarget()
            for _ in range(3):  # The second drop waits for the first.
                for spring in w.springs():
                    spring.jump(spring.target)
                w.place_bubble()
            w.fade = 1.0
            frame = w.grab()
            shapes = w.shapes()
            centered(shapes)
            pill, right, path, left, third, _ = shapes
            assert w.over_island(pill.center()) and not w.over_island(QPointF(1, 1))
            for actual, hit in ((left, w.wpill_rect), (right, w.bubble_rect), (third, w.bubble2_rect)):
                assert actual == hit, (actual, hit)
                if not actual.isEmpty():
                    assert w.over_island(actual.center())
                    assert not w.over_island(actual.topLeft())
            return frame

        for always in (True, False):
            di.settings.data["always"] = always
            for kinds in (["clock"], ["clock", "call"], ["call", "clock", "music"]):
                for weather in (False, True):
                    frame = settle(kinds, weather)
                    assert w.wpill_rect.isEmpty() != weather
                    assert w.bubble_rect.isEmpty() == (len(kinds) < 2)
                    assert w.bubble2_rect.isEmpty() == (len(kinds) < 3)
                    if kinds[0] == "call" and always:
                        assert frame.save("cluster-weather.png" if weather else "cluster.png")
        for rect in (w.bubble2_rect, w.bubble_rect, w.wpill_rect):
            w.hover_check(rect.center())
            assert not w.enter_timer.isActive()
        w.hover_check(w.shapes()[0].center())
        assert w.enter_timer.isActive()
        w.enter_timer.stop()
        wheel = Mock()
        wheel.position.return_value = QPointF(1, 1)
        with patch.object(w.audio, "change") as change:
            w.wheelEvent(wheel)
            change.assert_not_called()
        QTest.mouseClick(w, Qt.LeftButton, pos=w.bubble2_rect.center().toPoint())
        assert w.pinned == "music" and w.swap[2] == "music"
        for i in range(51):
            t = i / 50
            centered(w._shapes(204, di.H, 1 - t, 1, 64, fly=(w.swap[1], t, "music")))
        w.pinned = w.swap = None
        settle(["call", "clock", "music"], True)
        QTest.mouseClick(w, Qt.LeftButton, pos=w.wpill_rect.center().toPoint())
        assert w.peek_kind == "weather" and w.swap[2] == "weather"
        for i in range(51):
            t = i / 50
            centered(w._shapes(204 + 180 * t, di.H + 128 * t, 1 - t, 0, 64, 1 - t, 36,
                                fly=(w.swap[1], t, "weather")))
        w.peek_until, w.peek_kind, w.swap = 0, None, None
        prev = None
        for i in range(101):
            t = i / 100
            shapes = w._shapes(204, di.H, t, 0, 92, t, 64)
            centered(shapes)
            x = shapes[0].left()
            assert prev is None or abs(prev - x) < 1
            prev = x
            centered(w._shapes(204, di.H + t * 100, 1 - t, 1 - t, 92, 1 - t, 64))
        for key in (0.8, 1.4):
            with patch.object(di, "FONT_K", key):
                for view in list(di.SIZES) + [("toast", k) for k in di.TOASTS]:
                    width, height = w.view_size(view)
                    centered(w._shapes(width, height, 1, 1, 92, 1, 64))
        for kind in ("call", "music", "weather", "agent", "timer", "focus"):
            settle([kind, "clock"], True, True)
            assert w.bubble_rect.isEmpty() and w.wpill_rect.isEmpty()
            if kind == "music":
                assert w.buttons["seek"].contains(w.bars["seek"].center())
            if kind in ("timer", "focus", "call") and w.buttons:
                first_btn = next(iter(w.buttons.values()))
                w._cursor_pos = first_btn.center()
                assert not w.grab().isNull()
                w._cursor_pos = None
        # Dynamic Island Hoversage live drop, click-to-expand HUD, and low-quota alert toast.
        sample_hs = {
            "live_count": 14, "today_tokens": 42_800_000, "today_text": "42.8M",
            "accent": "#10e88a", "remaining": True, "min_remaining": 18.0, "max_used": 82.0,
            "providers": [
                {"key": "claude", "id": "claude", "name": "Claude Code", "status": "connected",
                 "label": "5h Session", "used": 82.0, "shown": 18.0, "reset": "1h 12m", "remaining": True},
                {"key": "codex", "id": "codex", "name": "Codex JOSHUA", "status": "connected",
                 "label": "5h Session", "used": 44.0, "shown": 56.0, "reset": "3h 05m", "remaining": True},
                {"key": "antigravity", "id": "antigravity", "name": "Antigravity", "status": "connected",
                 "label": "Session", "used": 12.0, "shown": 88.0, "reset": "4h 40m", "remaining": True},
            ],
            "alerts": [
                {"fp": "claude|5h Session|2099|low", "key": "claude", "name": "Claude Code",
                 "label": "5h Session", "used": 93.0, "shown": 7.0, "reset": "1h 12m",
                 "remaining": True, "status": "connected"},
            ],
        }
        # Dynamic Island Hoversage drop and quota alerts are opt-in (OFF by default).
        w.hs_summary = None
        w.hs_seeded = True
        w.hs_alerts_seen = set()
        w.toast = None
        with patch.object(di.widgets, "hoversage_summary", return_value=sample_hs):
            w.check_hoversage()
        assert w.hs_summary is None and w.toast is None
        # When opted in, Hoversage drop, click-to-expand HUD, and low-quota alert toast work cleanly.
        with patch.dict(di.settings.data, hoversage_drop=True, quota_alerts=True):
            w.hs_summary = sample_hs
            assert settle(["clock", "hoversage"], True, False).save("cluster-hoversage.png")
            assert not w.bubble_rect.isEmpty()
            QTest.mouseClick(w, Qt.LeftButton, pos=w.bubble_rect.center().toPoint())
            assert w.peek_kind == "hoversage" and w.swap[2] == "hoversage"
            w.peek_until, w.peek_kind, w.swap = 0, None, None
            assert settle(["hoversage", "clock"], False, True).save("island-hoversage-card.png")
            assert "hs_open" in w.buttons
            w.hs_seeded = True
            w.hs_alerts_seen = set()
            with patch.object(di.widgets, "hoversage_summary", return_value=sample_hs):
                w.check_hoversage()
            assert w.toast and w.toast["kind"] == "quota"
            assert settle(["toast", "clock"], False, False).save("island-quota-toast.png")
        w.toast = None
        w.hs_summary = None
        # Expanded clock keeps sleek horizontal geometry with weather pill centered cleanly.
        assert not settle(["clock"], True, True).isNull()
        # Verify fmt_temp + new flagship skins render cleanly in Dynamic Island chrome.
        assert di.fmt_temp(28) == "28°" and di.fmt_temp(-4) == "-4°"
        import skins as di_skins
        for sid in ("obsidian", "prism", "aurora"):
            di_skins.apply(sid)
            w._chrome_key = None
            assert not settle(["clock", "music"], True).isNull()
        di_skins.apply("liquid")
        w._chrome_key = None
        settle(["music", "clock"])
        w.fade = 0.4
        w.grab()
        pill = w.shapes()[0]
        scale = 0.94 + 0.06 * di.ease((w.fade - 0.25) / 0.75)
        assert abs(w.buttons["next"].height() - pill.height() * scale) < 0.01
        w.old_view, w.fade = ("music", True), 0.1
        w.grab()
        assert not w.bars and not w.buttons
        w.toast = {"kind": "notif", "title": "Test", "app": "Long " * 50, "text": "Notice"}
        settle(["toast", "clock"], True)
        w.toast = None
        di.settings.data["line"] = True
        settle(["clock", "music"], True)
        assert w.view[0] == "line" and w.over_island(QPointF(w._center_x, 0))
        assert not w.over_island(QPointF(w._center_x, 15))
        w.items = []
        assert w.primary() == (None, None) and w.third is None
        # v0.5.0: static collapsed clock must settle and stop the animation timer (0 idle wakeups).
        di.settings.data["line"] = False
        w.ripples.clear()
        settle(["clock"], False)
        w.step()
        assert not w.anim.isActive(), "static collapsed clock kept anim timer active"
        # v0.5.0: Notifications.read() must skip SQLite open when DB/WAL stat signature is unchanged.
        import sense as di_sense
        if os.path.exists(di_sense.NOTIF_DB):
            n_reader = di_sense.Notifications()
            n_reader.read()
            with patch.object(di_sense.sqlite3, "connect", side_effect=AssertionError("unexpected sqlite open")):
                assert n_reader.read() == []
        # v0.6.0: XamlWindow filter, OS recovery, multi-monitor target_screen, media None guard, battery HUD toast.
        import screen as di_screen
        assert "XamlWindow" in di_screen.SHELL and di_screen.TASKBAR_CREATED_MSG > 0
        w.recover_display()
        for mon_val in ("primary", "cursor", "0", "99"):
            with patch.dict(di.settings.data, monitor=mon_val):
                assert w.target_screen() is not None
        import asyncio as _aio
        import media as di_media
        fake_sess = Mock()
        fake_sess.try_get_media_properties_async = lambda: _aio.sleep(0, result=None)
        fake_sess.get_timeline_properties.return_value = None
        fake_sess.get_playback_info.return_value = None
        m_dummy = Mock()
        m_dummy._session = lambda: _aio.sleep(0, result=fake_sess)
        assert _aio.run(di_media.Media._read(m_dummy)) is None
        w.power_prev = {"plugged": False, "charging": False, "percent": 82, "life_secs": 9000}
        w.power_warned.clear()
        w.power_checked = 0.0
        w.toast = None
        with patch.object(di_sense, "power_status",
                          return_value={"plugged": True, "charging": True, "percent": 84, "life_secs": None}), \
                patch.dict(di.settings.data, battery_toast=True):
            w.check_power()
        assert w.toast and w.toast["kind"] == "battery" and w.toast["state"] == "plugged"
        assert settle(["toast", "clock"], False, False).save("island-battery-toast.png")
        w.power_checked = 0.0
        w.toast = None
        with patch.object(di_sense, "power_status",
                          return_value={"plugged": False, "charging": False, "percent": 18, "life_secs": 3600}), \
                patch.dict(di.settings.data, battery_toast=True):
            w.check_power()
        assert w.toast and w.toast["kind"] == "battery" and w.toast["state"] == "unplugged"
        w.power_checked = 0.0
        w.toast = None
        with patch.object(di_sense, "power_status",
                          return_value={"plugged": False, "charging": False, "percent": 15, "life_secs": 2400}), \
                patch.dict(di.settings.data, battery_toast=True):
            w.check_power()
        assert w.toast and w.toast["kind"] == "battery" and w.toast["state"] == "low"
        w.toast = None
        # v0.7.0: Laptop Brightness HUD toast + interactive bar drag
        w.brightness_val = 60
        with patch.object(di_sense, "display_brightness", return_value=78), \
                patch.dict(di.settings.data, brightness_toast=True):
            w.check_brightness()
        assert w.toast and w.toast["kind"] == "brightness" and w.toast["level"] == 78
        assert settle(["toast", "clock"], False, False).save("island-brightness-toast.png")
        assert "bright" in w.bars and "bright" in w.buttons
        with patch.object(di_sense, "set_display_brightness", return_value=True) as set_br:
            w.drag = "bright"
            w.drag_to(w.bars["bright"].center())
            w.drag = None
            set_br.assert_called_once()
        w.toast = None
    w.poll()


def check_release():
    import updater
    import mods
    import bugreport
    from unittest.mock import Mock

    repo = "sscoob/liquid-desktop-scoob"
    assert updater.REPO == bugreport.REPO == repo and repo in mods.REPO
    assert Path(mods.STORE).parent.name == "LiquidDesktopScoob"
    installer = (ROOT / "tools/installer.iss").read_text("utf-8")
    for item in ("Widgets", "Island"):
        assert f'ValueName: "LiquidDesktopScoob{item}"' in installer
        assert f"DropRun('LiquidDesktopScoob{item}')" in installer
    assert "Programs\\LiquidDesktopScoob" in installer
    assert 'Name: "{userprograms}\\Liquid Desktop Scoob"' in installer
    assert 'Name: "{userprograms}\\Liquid Desktop Scoob\\{cm:Island}"' not in installer
    assert repo in bugreport.build_url()
    assert not hasattr(bugreport, "support")
    import applog
    assert "0.7.0" in bugreport.version() and applog._version(str(Path.cwd())).startswith("0.7.0 ")
    assert "AppVersion=0.7.0 " in installer and "AppVerName=Liquid Desktop Scoob 0.7.0" in installer
    assert '"version":"0.7.0"' in (ROOT / "tools/make_portable.ps1").read_text("utf-8")
    assert "version-0.7.0-" in (ROOT / "README.md").read_text("utf-8")
    for shared in ("applog.py", "skins.py", "lang.py", "ipc.py", "lang_en.json", "lang_es.json", "lang_uk.json"):
        assert (ROOT / WIDGETS / shared).read_bytes() == (ROOT / ISLAND / shared).read_bytes(), f"out of sync: {shared}"
    assert mods.check_entry(json.loads((ROOT / "mods/index.json").read_text("utf-8"))["mods"][0])
    for source in (repo, "Hirtou/liquid-desktop"):
        client = Mock(build="20261220.0100")
        assets = [{"name": name, "browser_download_url":
                   f"https://github.com/{source}/releases/download/v0.1.1/{name}"}
                  for name in ("version.json", updater.SETUP)]
        with patch.object(updater, "_get", side_effect=[
                json.dumps({"assets": assets, "tag_name": "v0.1.1"}), '{"build":"20261222.0100"}']):
            updater.Updater._check(client)
        assert client.found.emit.called == (source == repo)
        client.retry.emit.assert_not_called()


def child(token):
    folder = Path.cwd()
    assert folder.parent == ROOT / "build" / token and token.startswith("checks-")
    sys.path.insert(0, str(folder))
    sys.argv = ["main.py", "--cmd", "ping"]  # bypass early singleton before importing
    import main
    import ipc
    import applog
    from PySide6.QtCore import QTimer

    widgets = folder.name == WIDGETS
    sys.argv = ["main.py", "--tray"]
    main.autostart_enabled = lambda: False
    role = "Widgets" if widgets else "Island"
    assert main.MUTEX == "Local\\LiquidDesktopScoob." + role
    assert main.SERVER == "LiquidDesktopScoob-" + role
    assert all(os.environ[k] == "1" for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"))
    main.SERVER += token
    main.MUTEX += token
    if widgets:
        assert main.ISLAND_SERVER == main.sections.ISLAND_SERVER == "LiquidDesktopScoob-Island"
        assert main.sections.RUN_NAME == "LiquidDesktopScoobIsland"
        main.ISLAND_SERVER += token
        main.sections.ISLAND_SERVER += token
        main.watch_island = lambda app: None
        from widgets import hoversage
        hoversage.find_hoversage_exe = lambda: None
    else:
        import bridge
        assert bridge.SERVER == "LiquidDesktopScoob-Widgets"
        assert main.RUN_NAME == "LiquidDesktopScoobIsland"
        bridge.SERVER += token

    class TestApp(main.QApplication):
        def exec(self):
            deadline = time.monotonic() + 24

            def check():
                try:
                    if not widgets and not ipc.alive(bridge.SERVER) and time.monotonic() < deadline:
                        QTimer.singleShot(100, check)
                        return
                    assert ipc.alive(main.SERVER)
                    if widgets:
                        target = next(w for w in self.topLevelWidgets() if isinstance(w, main.Catalog))
                        check_release()
                        check_widgets(target)
                        ipc.send(main.SERVER, 'cfg {"section":"timer","set":{"left":42}}')
                    else:
                        target = next(w for w in self.topLevelWidgets() if type(w).__name__ == "Island")
                        check_island(target)
                        assert Path(bridge.widgets.dir) == folder.parent / WIDGETS
                        bridge.widgets.alive_checked = 0
                        assert bridge.widgets.running()
                        bridge.widgets.patch("focus", {"left": 123})
                    self.target = target
                    QTimer.singleShot(1500, finish)
                except Exception as err:
                    applog.error("check", err)
                    self.exit(1)

            def finish():
                if (widgets and time.monotonic() < deadline and
                        (main.config.section("focus").get("left") != 123
                         or main.config.section("timer").get("left") != 42)):
                    QTimer.singleShot(100, finish)
                    return
                try:
                    if widgets:
                        assert main.config.section("timer")["left"] == 42
                        assert main.config.section("focus")["left"] == 123
                        assert all(affinity(w) == 0 for w in self.target.instances.values())
                    else:
                        assert self.target.bg is not None and affinity(self.target) == 0
                    applog.line("CHECKS PASSED")
                    if widgets:
                        self.target.quit()
                    else:
                        self.quit()
                except Exception as err:
                    applog.error("finish", err)
                    self.exit(1)

            QTimer.singleShot(3000, check)
            return super().exec()

    main.QApplication = TestApp
    main.main()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "child":
        child(sys.argv[2])
    else:
        run()
