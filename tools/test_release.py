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
    for name in ("applog.py", "skins.py", "lang.py", "ipc.py", "lang_en.json", "lang_es.json", "lang_uk.json"):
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
    env = dict(os.environ, LOCALAPPDATA=str(folder), PYTHONUTF8="1")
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
                  ("Traceback", " ERR ", " CRASH ", "чёрн", "QThread: Destroyed", "QObject::"))]
        print(app, len(log.splitlines()), "log lines", len(errors), "errors")
        for line in log.splitlines():
            if "Display capture matched" in line:
                print(line)
        assert not errors, log.splitlines()[-14:]
        assert "CHECKS PASSED" in log
    assert codes == [0, 0], codes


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
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest

    assert core.stream_mode() and catalog.on_shots.isChecked()
    assert all(affinity(w) == 0 for w in catalog.instances.values())
    assert {"player", "clipboard"} <= set(catalog.instances)
    if os.getenv("LIQUID_NO_RUST"):
        assert glass._rust is None
    elif any(Path.cwd().glob("liquid_glass.cp312-*.pyd")):
        assert glass._rust is not None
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
    catalog.toggle(widgets.HoversageWidget)
    hs_w = catalog.instances["hoversage"]
    assert hs_w.isVisible() and affinity(hs_w) == 0
    assert not hs_w.grab().isNull()
    hs_w.toggle_percent_mode()
    hs_w.toggle_show_collapsed()
    catalog.toggle(widgets.HoversageWidget)
    assert "hoversage" not in catalog.instances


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
    assert repo in bugreport.build_url()
    assert "0.1.1" in bugreport.version()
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
    else:
        import bridge
        assert bridge.SERVER == "LiquidDesktopScoob-Widgets"
        assert main.RUN_NAME == "LiquidDesktopScoobIsland"
        bridge.SERVER += token

    class TestApp(main.QApplication):
        def exec(self):
            def check():
                try:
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
                except Exception as err:
                    applog.error("check", err)
                    self.exit(1)

            def finish():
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
            QTimer.singleShot(10000, finish)
            return super().exec()

    main.QApplication = TestApp
    main.main()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "child":
        child(sys.argv[2])
    else:
        run()
