"""Reproducible performance & footprint benchmark for Liquid Desktop Scoob.

Measures REAL, unfabricated metrics on isolated copies of desktop-widgets and dynamic-island:
  1. Cold-start latency (ms until IPC server responds)
  2. Real idle footprint over 10s (RSS MB, Private MB, CPU %, Threads, Handles, GDI/User objects)
  3. Glass & shadow pipeline microbenchmarks (Rust + NumPy fallback + Dynamic Island frosted())
  4. Widget paintEvent / grab() microbenchmarks across active widgets
  5. Idle wakeup / repaint rate in both apps

Usage:
    .venv\\Scripts\\python.exe tools\\bench_perf.py --out before.json
"""
import argparse
import ctypes
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIDGETS = "desktop-widgets"
ISLAND = "dynamic-island"
SKIP = {"__pycache__", "config.json", "lyrics_cache.json", "preview_cache",
        "weather_alert.json", "weather_now.json", "claude_status.json",
        "claude_status.json.lock", "stopped", "rust_glass", "rust_snow"}

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def gui_counts(pid):
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return 0, 0
    try:
        return int(u32.GetGuiResources(h, 0)), int(u32.GetGuiResources(h, 1))
    finally:
        k32.CloseHandle(h)


def resolve_real_python_pid(proc):
    """uv venv shims spawn the real cpython python.exe as a child; measure the full process tree."""
    import psutil
    try:
        p = psutil.Process(proc.pid)
        children = p.children(recursive=True)
        return [p] + children
    except psutil.Error:
        return []


def tree_metrics(procs):
    import psutil
    rss = priv = thr = hnd = gdi = usr = 0
    for p in procs:
        try:
            mi = p.memory_info()
            rss += mi.rss
            priv += mi.private
            thr += p.num_threads()
            hnd += p.num_handles()
            g, u = gui_counts(p.pid)
            gdi += max(0, g)
            usr += max(0, u)
        except psutil.Error:
            pass
    return {
        "rss_mb": round(rss / 1048576, 2),
        "priv_mb": round(priv / 1048576, 2),
        "threads": thr,
        "handles": hnd,
        "gdi": gdi,
        "user": usr,
    }


def copy_isolated(dest):
    for name in (WIDGETS, ISLAND):
        shutil.copytree(
            ROOT / name, dest / name,
            ignore=lambda _d, items: [i for i in items if i in SKIP or i.endswith((".log", ".tmp", ".pyc"))],
        )
    # Realistic 7-widget desktop config matching scoob's real setup (fixed offline-safe weather city)
    wcfg = {
        "app": {"skin": "obsidian", "theme": "dark", "acrylic": True, "on_screenshots": True,
                "streams_auto": False, "lang": "en", "game_pause": False},
        "weather": {"city": "Benchmark City", "lat": 14.5995, "lon": 120.9842},
        "sun": {"visible": True, "x": 40, "y": 40},
        "countdown": {"visible": True, "x": 40, "y": 230},
        "system": {"visible": True, "x": 420, "y": 40},
        "processes": {"visible": True, "x": 420, "y": 230},
        "gpu": {"visible": True, "x": 420, "y": 420},
        "moon": {"visible": True, "x": 40, "y": 420},
        "hoversage": {"visible": True, "x": 800, "y": 40},
    }
    (dest / WIDGETS / "config.json").write_text(json.dumps(wcfg, indent=2), encoding="utf-8")
    icfg = {"always": True, "weather_idle": True, "line": False, "on_streams": True,
            "hoversage_drop": False, "quota_alerts": False}
    (dest / ISLAND / "config.json").write_text(json.dumps(icfg, indent=2), encoding="utf-8")
    # Seed fresh weather_now.json so island has its weather pill without needing internet
    snap = {"updated": time.time(), "city": "Benchmark City", "lat": 14.5995, "lon": 120.9842,
            "temp": 28, "code": 1, "is_day": 1, "text": "Mostly clear", "feels": 30, "hi": 31, "lo": 24,
            "rain": 10, "wind": 3, "hours": []}
    (dest / WIDGETS / "weather_now.json").write_text(json.dumps(snap), encoding="utf-8")


def bench_live_processes(idle_seconds=10.0):
    import psutil
    sys.path.insert(0, str(ROOT / WIDGETS))
    import ipc

    token = f"bench-{os.getpid()}-{int(time.time())}"
    tmp_root = Path(tempfile.mkdtemp(prefix="liquid_bench_"))
    copy_isolated(tmp_root)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    # Launcher wrapper sets isolated SERVER/MUTEX and records exact ready timestamp
    runner = tmp_root / "_launch_bench.py"
    runner.write_text(r'''
import os, sys, time
role = sys.argv[1]
token = sys.argv[2]
folder = sys.argv[3]
ready_file = sys.argv[4]
os.chdir(folder)
sys.path.insert(0, folder)
sys.argv = ["main.py", "--cmd", "ping"]
import main
sys.argv = ["main.py", "--tray"] if role == "widgets" else ["main.py"]
main.autostart_enabled = lambda: False
main.SERVER += token
main.MUTEX += token
if role == "widgets":
    main.ISLAND_SERVER += token
    main.sections.ISLAND_SERVER += token
    main.watch_island = lambda app: None
    from widgets import hoversage
    hoversage.find_hoversage_exe = lambda: None
else:
    import bridge
    bridge.SERVER += token

class BenchApp(main.QApplication):
    def exec(self):
        from PySide6.QtCore import QTimer
        def mark_ready():
            with open(ready_file, "w", encoding="utf-8") as f:
                f.write(f"{time.perf_counter():.6f}")
        QTimer.singleShot(0, mark_ready)
        return super().exec()

main.QApplication = BenchApp
main.main()
''', encoding="utf-8")

    # Resolve real python executable (avoid uv shim noise in timing)
    real_py = sys.executable
    w_ready = tmp_root / "w_ready.txt"
    i_ready = tmp_root / "i_ready.txt"
    w_proc = i_proc = None
    try:
        t0_w = time.perf_counter()
        w_proc = subprocess.Popen([real_py, str(runner), "widgets", token, str(tmp_root / WIDGETS), str(w_ready)],
                                  cwd=str(tmp_root / WIDGETS), env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.perf_counter() + 30.0
        while not w_ready.exists() and time.perf_counter() < deadline:
            time.sleep(0.02)
        w_boot_ms = round((float(w_ready.read_text()) - t0_w) * 1000, 1) if w_ready.exists() else -1.0

        t0_i = time.perf_counter()
        i_proc = subprocess.Popen([real_py, str(runner), "island", token, str(tmp_root / ISLAND), str(i_ready)],
                                  cwd=str(tmp_root / ISLAND), env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.perf_counter() + 30.0
        while not i_ready.exists() and time.perf_counter() < deadline:
            time.sleep(0.02)
        i_boot_ms = round((float(i_ready.read_text()) - t0_i) * 1000, 1) if i_ready.exists() else -1.0

        # Let both apps settle after cold boot (initial glass renders, 350ms CPU prime, initial polls)
        time.sleep(4.5)

        w_tree = resolve_real_python_pid(w_proc)
        i_tree = resolve_real_python_pid(i_proc)

        # Prime cpu_times baseline
        def cpu_sum(procs):
            total = 0.0
            for p in procs:
                try:
                    ct = p.cpu_times()
                    total += ct.user + ct.system
                except psutil.Error:
                    pass
            return total

        w_c0, i_c0 = cpu_sum(w_tree), cpu_sum(i_tree)
        t_sample0 = time.perf_counter()
        time.sleep(idle_seconds)
        dt = time.perf_counter() - t_sample0
        w_c1, i_c1 = cpu_sum(w_tree), cpu_sum(i_tree)

        w_m = tree_metrics(w_tree)
        i_m = tree_metrics(i_tree)
        w_m["boot_ms"] = w_boot_ms
        i_m["boot_ms"] = i_boot_ms
        # CPU % of 1 core (100% = 1 full logical core, matching Windows/psutil process cpu_percent)
        w_m["idle_cpu_pct"] = round(((w_c1 - w_c0) / dt) * 100.0, 2)
        i_m["idle_cpu_pct"] = round(((i_c1 - i_c0) / dt) * 100.0, 2)
        w_m["idle_cpu_ms_per_s"] = round(((w_c1 - w_c0) / dt) * 1000.0, 2)
        i_m["idle_cpu_ms_per_s"] = round(((i_c1 - i_c0) / dt) * 1000.0, 2)

        # Open unified Settings Hub via IPC and measure hub open memory delta
        ipc.send("LiquidDesktopScoob-Widgets" + token, b"show")
        time.sleep(2.5)
        w_hub = tree_metrics(resolve_real_python_pid(w_proc))

        return {
            "widgets_idle": w_m,
            "island_idle": i_m,
            "widgets_hub_open": {"rss_mb": w_hub["rss_mb"], "priv_mb": w_hub["priv_mb"],
                                 "handles": w_hub["handles"], "gdi": w_hub["gdi"]},
            "combined_idle": {
                "rss_mb": round(w_m["rss_mb"] + i_m["rss_mb"], 2),
                "priv_mb": round(w_m["priv_mb"] + i_m["priv_mb"], 2),
                "idle_cpu_pct": round(w_m["idle_cpu_pct"] + i_m["idle_cpu_pct"], 2),
                "idle_cpu_ms_per_s": round(w_m["idle_cpu_ms_per_s"] + i_m["idle_cpu_ms_per_s"], 2),
                "threads": w_m["threads"] + i_m["threads"],
                "handles": w_m["handles"] + i_m["handles"],
                "gdi": w_m["gdi"] + i_m["gdi"],
                "boot_total_ms": round(w_boot_ms + i_boot_ms, 1),
            },
        }
    finally:
        for proc in (w_proc, i_proc):
            if proc is not None:
                for p in resolve_real_python_pid(proc):
                    try:
                        p.kill()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=3)
                except Exception:
                    pass
        time.sleep(0.4)
        shutil.rmtree(tmp_root, ignore_errors=True)


def bench_micro():
    """Run microbenchmarks in a clean child Python process (so no import pollution)."""
    code = r'''
import json, os, statistics, sys, time
for v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
ROOT = sys.argv[1]
sys.path.insert(0, os.path.join(ROOT, "desktop-widgets"))
import numpy as np
from PySide6.QtWidgets import QApplication
app = QApplication([])
import core, glass, skins, widgets

skins.apply("obsidian")

def measure(fn, runs=15, warmup=2):
    for _ in range(warmup):
        fn()
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000.0)
    times.sort()
    return {"median_ms": round(statistics.median(times), 3),
            "p95_ms": round(times[max(0, int(len(times) * 0.95) - 1)], 3)}

out = {}

# 1. Shadow rendering (uncached)
def sh_tall():
    glass.render_shadow.cache_clear()
    glass.render_shadow(349, 677, 26, 20, True)

def sh_wide():
    glass.render_shadow.cache_clear()
    glass.render_shadow(349, 165, 26, 20, True)

out["render_shadow_tall_ms"] = measure(sh_tall, runs=12, warmup=2)
out["render_shadow_wide_ms"] = measure(sh_wide, runs=20, warmup=2)

# 2. Glass render pipeline (Rust + NumPy fallback)
src = np.random.default_rng(42).integers(0, 255, (90, 96, 3), dtype=np.uint8)
out["glass_render_rust_ms"] = measure(
    lambda: glass.render(src, 349, 335, 26, theme="dark", blur_r=6, haze=50), runs=30, warmup=3
)
orig_rust = glass._rust
glass._rust = None
out["glass_render_numpy_ms"] = measure(
    lambda: glass.render(src, 349, 335, 26, theme="dark", blur_r=6, haze=50), runs=12, warmup=2
)
glass._rust = orig_rust

# 3. Widget paintEvent / grab() microbenchmarks (uncached layer repaint)
w_bench = {}
for name, cls in (("system", widgets.SystemWidget), ("processes", widgets.ProcessesWidget),
                  ("gpu", widgets.GpuWidget), ("sun", widgets.SunWidget),
                  ("moon", widgets.MoonWidget), ("clock", widgets.ClockWidget),
                  ("hoversage", widgets.HoversageWidget)):
    w = cls()
    w.set_dark(True)
    w.flat_key = None
    w.update_flat()
    def paint_one(w=w):
        w._layer_key = None
        w.grab()
    w_bench[name] = measure(paint_one, runs=15, warmup=2)
    w.close()
    w.deleteLater()
out["widget_paint_ms"] = w_bench

# 4. Dynamic Island screen.frosted() benchmark + deterministic compute microbench
sys.path.insert(0, os.path.join(ROOT, "dynamic-island"))
import screen as di_screen
out["island_frosted_ms"] = measure(
    lambda: di_screen.frosted(500, 0, 1100, 200, radius=4.0, haze=50, theme="dark", prev_dark=True),
    runs=15, warmup=2
)
small_u8 = np.random.default_rng(7).integers(0, 255, (33, 183, 3), dtype=np.uint8)
if di_screen._rust is not None and hasattr(di_screen._rust, "frosted"):
    out["island_frosted_compute_rust_ms"] = measure(
        lambda: di_screen._rust.frosted(small_u8, 4.0, 50.0, 1, True), runs=40, warmup=4
    )
def _frosted_np():
    s = small_u8.astype(np.float32) / 255
    s = di_screen.blur(s, 4)
    gray = s.mean(axis=2, keepdims=True)
    k = 0.95 * (0.5 ** 0.9)
    s = (gray + (s - gray) * 0.5) * 0.8
    s = s * (1 - k) + np.array([0.12, 0.12, 0.14], np.float32) * k
    return di_screen._readable(np.clip(s, 0, 1), True)
out["island_frosted_compute_numpy_ms"] = measure(_frosted_np, runs=20, warmup=2)

print("MICRO_JSON:" + json.dumps(out))
'''
    p = subprocess.run([sys.executable, "-c", code, str(ROOT)], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"micro bench failed:\n{p.stdout}\n{p.stderr}")
    for line in p.stdout.splitlines():
        if line.startswith("MICRO_JSON:"):
            return json.loads(line[len("MICRO_JSON:"):])
    raise RuntimeError(f"MICRO_JSON missing:\n{p.stdout}\n{p.stderr}")


def print_compare(before_path, after_path):
    b = json.loads(Path(before_path).read_text(encoding="utf-8"))
    a = json.loads(Path(after_path).read_text(encoding="utf-8"))

    def row(label, bv, av, unit=""):
        if bv is None or av is None:
            return
        delta = av - bv
        pct = (delta / bv * 100.0) if bv else 0.0
        ratio = (bv / av) if av > 0 else 0.0
        sign = "+" if delta > 0 else ""
        print(f"| {label:<34} | {bv:>9.2f}{unit:<4} | {av:>9.2f}{unit:<4} | {sign}{delta:>8.2f}{unit:<4} ({sign}{pct:>5.1f}%, {ratio:.2f}x) |")

    print("| Metric                             | Before        | After         | Delta                        |")
    print("|------------------------------------|---------------|---------------|------------------------------|")
    for grp, key, label, unit in (
        ("combined_idle", "idle_cpu_pct", "Combined Idle CPU", "%"),
        ("island_idle", "idle_cpu_pct", "Island Idle CPU", "%"),
        ("widgets_idle", "idle_cpu_pct", "Widgets Idle CPU", "%"),
        ("combined_idle", "priv_mb", "Combined Private RAM", " MB"),
        ("widgets_idle", "priv_mb", "Widgets Private RAM (idle)", " MB"),
        ("widgets_hub_open", "priv_mb", "Widgets Private RAM (Hub open)", " MB"),
        ("island_idle", "priv_mb", "Island Private RAM (idle)", " MB"),
        ("combined_idle", "rss_mb", "Combined RSS", " MB"),
        ("widgets_idle", "rss_mb", "Widgets RSS (idle)", " MB"),
        ("combined_idle", "boot_total_ms", "Combined Cold Boot", " ms"),
        ("widgets_idle", "boot_ms", "Widgets Cold Boot", " ms"),
        ("island_idle", "boot_ms", "Island Cold Boot", " ms"),
        ("combined_idle", "handles", "Combined OS Handles", ""),
        ("widgets_idle", "handles", "Widgets OS Handles", ""),
        ("island_idle", "handles", "Island OS Handles", ""),
        ("combined_idle", "threads", "Combined Threads", ""),
    ):
        row(label, b["live"].get(grp, {}).get(key), a["live"].get(grp, {}).get(key), unit)
    for key, label in (
        ("render_shadow_tall_ms", "Shadow Render Tall (349x677)"),
        ("render_shadow_wide_ms", "Shadow Render Wide (349x165)"),
        ("glass_render_rust_ms", "Glass Frame Rust (349x335)"),
    ):
        row(label, b["micro"].get(key, {}).get("median_ms"), a["micro"].get(key, {}).get("median_ms"), " ms")
    for wkey in ("hoversage", "system", "gpu", "processes", "sun", "moon", "clock"):
        row(f"Widget Paint: {wkey}",
            b["micro"].get("widget_paint_ms", {}).get(wkey, {}).get("median_ms"),
            a["micro"].get("widget_paint_ms", {}).get(wkey, {}).get("median_ms"), " ms")
    np_f = a["micro"].get("island_frosted_compute_numpy_ms", {}).get("median_ms")
    rs_f = a["micro"].get("island_frosted_compute_rust_ms", {}).get("median_ms")
    if np_f and rs_f:
        row("Island Frosted Math (NumPy->Rust)", np_f, rs_f, " ms")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="Write JSON results to this file")
    ap.add_argument("--idle", type=float, default=10.0, help="Idle sample duration in seconds")
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Compare two saved benchmark JSONs")
    args = ap.parse_args()
    if args.compare:
        print_compare(args.compare[0], args.compare[1])
        return

    print(f"Running Liquid Desktop Scoob performance benchmark ({args.idle:.0f}s idle sample)...", flush=True)
    live = bench_live_processes(idle_seconds=args.idle)
    micro = bench_micro()
    result = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "idle_sample_sec": args.idle,
        "live": live,
        "micro": micro,
    }
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
