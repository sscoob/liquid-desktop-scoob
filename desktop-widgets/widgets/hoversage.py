"""Hoversage: live AI provider quotas, token usage, and reset timers synced directly from Hoversage."""
from datetime import datetime, timedelta, timezone
import json
import os
import shutil
import subprocess
import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen

import applog
import skins
from core import DesktopWidget, activity, config, grid
from lang import tr
from widgets import kit

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HOVERSAGE_REPO_EXE = r"C:\Documents\Github Repos\My Projects\hoversage\target\release\hoversage.exe"
STATUS_LIVE = {"connected", "rate_limited"}
SEG_COLORS = (
    QColor("#4ade80"),
    QColor("#60a5fa"),
    QColor("#c084fc"),
    QColor("#fb923c"),
    QColor("#38bdf8"),
)


def hoversage_data_dir():
    """Return the Hoversage config/cache directory (%APPDATA%\\Hoversage or %LOCALAPPDATA%\\Hoversage)."""
    candidates = []
    for env in ("APPDATA", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(os.path.join(base, "Hoversage"))
    for path in candidates:
        if os.path.isfile(os.path.join(path, "last_good.json")) or os.path.isfile(os.path.join(path, "config.json")):
            return path
    return candidates[0] if candidates else ""


def find_hoversage_exe():
    """Locate the newest installed or built hoversage.exe dynamically."""
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = []
    if local:
        candidates.append(os.path.join(local, "Programs", "Hoversage", "hoversage.exe"))
    candidates.append(HOVERSAGE_REPO_EXE)
    which = shutil.which("hoversage")
    if which:
        candidates.append(which)
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def _read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


def _file_sig(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def parse_iso(value):
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_tokens(count):
    try:
        n = int(count or 0)
    except (ValueError, TypeError):
        n = 0
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def format_percent(val):
    try:
        v = float(val)
    except (ValueError, TypeError):
        return "0"
    if v != v or v <= 0.0:
        return "0"
    if v < 0.5:
        return "<1"
    if v >= 100.0:
        return "100"
    if v >= 99.5:
        return "99"
    return f"{round(v):.0f}"


def format_reset(resets_at, now_utc):
    dt = parse_iso(resets_at)
    if dt is None:
        return ""
    secs = int((dt - now_utc).total_seconds())
    if secs <= 0:
        return "now"
    if secs < 60:
        return "soon"
    mins = secs // 60
    hours = mins // 60
    days = hours // 24
    if days > 0:
        rem_h = hours % 24
        return f"{days}d {rem_h}h" if rem_h else f"{days}d"
    if hours > 0:
        rem_m = mins % 60
        return f"{hours}h {rem_m}m" if rem_m else f"{hours}h"
    return f"{mins}m"


def format_synced_ago(ts_utc, now_utc):
    if ts_utc is None:
        return tr("Нет данных")
    secs = max(0, int((now_utc - ts_utc).total_seconds()))
    if secs < 5:
        return tr("Только что")
    if secs < 60:
        return tr("{}с назад").format(secs)
    mins = secs // 60
    if mins < 60:
        return tr("{}м назад").format(mins)
    hours = mins // 60
    return tr("{}ч назад").format(hours)


def provider_key(snap):
    pid = str(snap.get("id") or "").strip()
    aid = str(snap.get("account_id") or "").strip()
    return f"{pid}:{aid}" if aid else pid


def short_label(snap, nicknames):
    key = provider_key(snap)
    if key in nicknames and str(nicknames[key]).strip():
        return str(nicknames[key]).strip()
    lbl = str(snap.get("account_label") or snap.get("name") or snap.get("id") or "").strip()
    if lbl.lower().startswith("antigravity "):
        rest = lbl[12:].strip()
        return f"AG {rest}" if rest else "AG"
    return lbl or key


def display_name(snap, nicknames):
    key = provider_key(snap)
    if key in nicknames and str(nicknames[key]).strip():
        return str(nicknames[key]).strip()
    return str(snap.get("name") or snap.get("account_label") or snap.get("id") or key)


def pace_position(bar, now_utc, show_remaining):
    win = bar.get("window_seconds")
    dt = parse_iso(bar.get("resets_at"))
    if not win or dt is None:
        return None
    try:
        win = float(win)
    except (ValueError, TypeError):
        return None
    if win <= 0:
        return None
    rem = (dt - now_utc).total_seconds()
    if rem <= 0 or rem > win:
        return None
    frac_left = rem / win
    pos = frac_left if show_remaining else (1.0 - frac_left)
    return max(0.02, min(0.98, pos))


def bar_color(used_percent):
    try:
        u = float(used_percent)
    except (ValueError, TypeError):
        u = 0.0
    if u >= 95.0:
        return kit.RED
    if u >= 75.0:
        return kit.AMBER
    return kit.GREEN


def normalize_snapshots(raw):
    """Accept either Hoversage last_good.json dict or `hoversage --json` UsageReport."""
    items = []
    updated = None
    if isinstance(raw, dict):
        if isinstance(raw.get("providers"), list):
            items = [p for p in raw["providers"] if isinstance(p, dict)]
            updated = parse_iso(raw.get("updated_at"))
        else:
            for k, v in raw.items():
                if isinstance(v, dict) and v.get("id"):
                    item = dict(v)
                    item.setdefault("_key", k)
                    items.append(item)
    elif isinstance(raw, list):
        items = [p for p in raw if isinstance(p, dict)]
    if updated is None:
        stamps = [parse_iso(p.get("fetched_at")) for p in items]
        stamps = [t for t in stamps if t is not None]
        updated = max(stamps) if stamps else None
    return items, updated


def build_view_model(raw_snaps, hs_cfg, daily_data, period="today", show_remaining=True,
                     local_collapsed=None, show_collapsed=True):
    """Build sorted provider list and token summary matching Hoversage's config."""
    snaps, updated_at = normalize_snapshots(raw_snaps)
    hs_cfg = hs_cfg if isinstance(hs_cfg, dict) else {}
    daily_data = daily_data if isinstance(daily_data, dict) else {}

    hidden_pids = set(hs_cfg.get("hidden_providers") or [])
    hidden_accts = set(hs_cfg.get("hidden_accounts") or [])
    pinned = set(hs_cfg.get("pinned_accounts") or [])
    nicknames = hs_cfg.get("account_nicknames") if isinstance(hs_cfg.get("account_nicknames"), dict) else {}
    cfg_collapsed = set(hs_cfg.get("collapsed_providers") or [])
    collapsed = set(cfg_collapsed) if local_collapsed is None else set(local_collapsed)
    show_disc = bool(hs_cfg.get("show_disconnected", False))
    sort_order = str(hs_cfg.get("sort_order") or "default").lower()

    visible = []
    live_count = 0
    for s in snaps:
        pid = str(s.get("id") or "")
        key = provider_key(s)
        if pid in hidden_pids or key in hidden_accts:
            continue
        status = str(s.get("status") or "not_detected").lower()
        if status in STATUS_LIVE:
            live_count += 1
        elif not show_disc:
            continue
        visible.append((key, s))

    def _peak_used(s):
        bars = s.get("bars") or []
        vals = []
        for b in bars:
            try:
                vals.append(float(b.get("used_percent", 0.0)))
            except (ValueError, TypeError):
                pass
        return max(vals) if vals else -1.0

    def _sort_key(pair):
        key, s = pair
        is_pin = 0 if key in pinned else 1
        is_col = 1 if key in collapsed else 0
        has_bars = 0 if (s.get("bars") or []) else 1
        name = display_name(s, nicknames).lower()
        if sort_order in ("name", "alpha", "alphabetical"):
            return (is_pin, is_col, name, key)
        if sort_order in ("usage", "most_used", "hot"):
            return (is_pin, is_col, -_peak_used(s), name, key)
        if sort_order in ("remaining", "least_left"):
            return (is_pin, is_col, -_peak_used(s), name, key)
        return (is_pin, is_col, has_bars, name, key)

    visible.sort(key=_sort_key)

    # Token totals + top contributors + 7-day trend
    today_dt = datetime.now().date()
    last7_keys = [(today_dt - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    days_map = daily_data.get("days") if isinstance(daily_data.get("days"), dict) else {}
    accts_map = daily_data.get("accounts") if isinstance(daily_data.get("accounts"), dict) else {}
    trend_7d = [int(days_map.get(d, 0) or 0) for d in last7_keys]

    contrib = []
    total_tokens = 0
    tools_with_tokens = 0
    field = {"today": "today_tokens", "7d": "week_tokens", "30d": "month_tokens"}.get(period, "today_tokens")
    for key, s in visible:
        lt = s.get("local_tokens") if isinstance(s.get("local_tokens"), dict) else None
        if not lt:
            continue
        t_val = int(lt.get(field, 0) or 0)
        any_val = int(lt.get("today_tokens", 0) or 0) + int(lt.get("week_tokens", 0) or 0) + int(lt.get("month_tokens", 0) or 0)
        if any_val > 0 or t_val > 0:
            tools_with_tokens += 1
        if t_val > 0:
            total_tokens += t_val
            contrib.append((short_label(s, nicknames), t_val))
    contrib.sort(key=lambda x: -x[1])

    providers_out = []
    for key, s in visible:
        is_col = key in collapsed
        if not show_collapsed and is_col:
            continue
        acct_days = accts_map.get(key) if isinstance(accts_map.get(key), dict) else {}
        spark = [int(acct_days.get(d, 0) or 0) for d in last7_keys]
        providers_out.append({
            "key": key,
            "id": str(s.get("id") or ""),
            "name": display_name(s, nicknames),
            "status": str(s.get("status") or "not_detected").lower(),
            "plan": s.get("plan") or "",
            "badge": s.get("badge") or "",
            "note": s.get("note") or "",
            "bars": [b for b in (s.get("bars") or []) if isinstance(b, dict)],
            "local_tokens": s.get("local_tokens") if isinstance(s.get("local_tokens"), dict) else None,
            "spark": spark,
            "collapsed": is_col,
            "pinned": key in pinned,
        })

    return {
        "live_count": live_count,
        "updated_at": updated_at,
        "total_tokens": total_tokens,
        "tools_count": tools_with_tokens,
        "contributors": contrib,
        "trend_7d": trend_7d,
        "providers": providers_out,
        "show_total_tokens": bool(hs_cfg.get("show_total_tokens", True)),
        "show_remaining": show_remaining,
    }


class HoversageWidget(DesktopWidget):
    key = "hoversage"
    title = "Hoversage"
    description = tr("Все AI-провайдеры, лимиты и токены из Hoversage")
    SHAPES = {
        "tall": (tr("Высокий"), grid(2, 3)),
        "compact": (tr("Компактный"), grid(2, 2)),
        "large": (tr("Большой"), grid(3, 3)),
    }

    _version_ready = Signal(str)
    _refresh_ready = Signal(object)

    def __init__(self, **kw):
        super().__init__(**kw)
        self.cfg.setdefault("shape", "tall")
        self.cfg.setdefault("period", None)
        self.cfg.setdefault("percent_display", None)
        self.cfg.setdefault("show_collapsed", True)
        self.apply_shape()

        self._raw_snaps = {}
        self._hs_cfg = {}
        self._daily = {}
        self._file_sigs = {}
        self._exe_path = None
        self._exe_sig = None
        self._hs_version = ""
        self._refreshing = False
        self._scroll = 0.0
        self._max_scroll = 0.0
        self._local_collapsed = None
        self._hit_refresh = None
        self._hit_periods = {}
        self._hit_mode = None
        self._hit_filter = None
        self._hit_cards = []
        self._view = build_view_model({}, {}, {})

        self._version_ready.connect(self._on_version)
        self._refresh_ready.connect(self._on_refresh_done)

        self._load_files(force=True)
        self._check_binary_version()
        if not self._raw_snaps and not getattr(self, "is_preview", False):
            self.trigger_cli_refresh()

        self.poll_timer = QTimer(self, interval=2000, timeout=self._poll)
        self.poll_timer.start()

    def _effective_period(self):
        p = self.cfg.get("period")
        if p in ("today", "7d", "30d"):
            return p
        cfg_p = str(self._hs_cfg.get("token_period") or "today").lower()
        return cfg_p if cfg_p in ("today", "7d", "30d") else "today"

    def _effective_remaining(self):
        mode = self.cfg.get("percent_display")
        if mode in ("remaining", "used"):
            return mode == "remaining"
        return str(self._hs_cfg.get("percent_display") or "remaining").lower() != "used"

    def _rebuild_view(self):
        self._view = build_view_model(
            self._raw_snaps,
            self._hs_cfg,
            self._daily,
            period=self._effective_period(),
            show_remaining=self._effective_remaining(),
            local_collapsed=self._local_collapsed,
            show_collapsed=bool(self.cfg.get("show_collapsed", True)),
        )
        self.update()

    def _load_files(self, force=False):
        data_dir = hoversage_data_dir()
        if not data_dir:
            return False
        changed = False
        for fname, attr in (
            ("last_good.json", "_raw_snaps"),
            ("config.json", "_hs_cfg"),
            ("daily_tokens.json", "_daily"),
        ):
            path = os.path.join(data_dir, fname)
            sig = _file_sig(path)
            if force or sig != self._file_sigs.get(fname):
                self._file_sigs[fname] = sig
                data = _read_json(path)
                if data is not None:
                    setattr(self, attr, data)
                    if fname == "config.json" and self._local_collapsed is not None:
                        self._local_collapsed = None
                    changed = True
        if changed or force:
            self._rebuild_view()
        return changed

    def _check_binary_version(self):
        exe = find_hoversage_exe()
        sig = _file_sig(exe) if exe else None
        if exe == self._exe_path and sig == self._exe_sig:
            return
        self._exe_path = exe
        self._exe_sig = sig
        if not exe:
            self._hs_version = ""
            return
        if getattr(self, "is_preview", False):
            return

        def work(path=exe):
            ver = ""
            try:
                out = subprocess.check_output(
                    [path, "--version"],
                    stderr=subprocess.STDOUT,
                    timeout=5,
                    creationflags=NO_WINDOW,
                ).decode("utf-8", errors="replace").strip()
                parts = out.split()
                if parts:
                    ver = parts[-1] if parts[-1].startswith("v") else f"v{parts[-1]}"
            except (OSError, subprocess.SubprocessError):
                ver = ""
            try:
                self._version_ready.emit(ver)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_version(self, ver):
        if ver != self._hs_version:
            self._hs_version = ver
            self.update()

    def _poll(self):
        if activity.paused(self):
            return
        changed = self._load_files(force=False)
        self._check_binary_version()
        if not changed and self._view.get("updated_at") is not None:
            self.update()  # keep "Synced Ns ago" and reset countdowns fresh

    def trigger_cli_refresh(self):
        if self._refreshing:
            return
        exe = find_hoversage_exe()
        if not exe:
            self._load_files(force=True)
            return
        self._refreshing = True
        self.update()

        def work(path=exe):
            payload = None
            try:
                out = subprocess.check_output(
                    [path, "--json"],
                    stderr=subprocess.DEVNULL,
                    timeout=25,
                    creationflags=NO_WINDOW,
                ).decode("utf-8", errors="replace")
                payload = json.loads(out)
            except Exception as ex:
                applog.error("hoversage.cli_refresh", ex)
            try:
                self._refresh_ready.emit(payload)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_refresh_done(self, payload):
        self._refreshing = False
        if isinstance(payload, dict) and payload.get("providers"):
            self._raw_snaps = payload
        self._load_files(force=True)
        self._rebuild_view()

    def open_hoversage(self):
        exe = find_hoversage_exe()
        if not exe:
            return
        try:
            subprocess.Popen([exe, "--open"], creationflags=NO_WINDOW)
        except OSError as ex:
            applog.error("hoversage.open", ex)

    def add_actions(self, menu):
        menu.addAction(tr("Обновить"), self.trigger_cli_refresh)
        if find_hoversage_exe():
            menu.addAction(tr("Открыть Hoversage"), self.open_hoversage)
        a_mode = menu.addAction(tr("Показывать остаток (% Left)"), self.toggle_percent_mode)
        a_mode.setCheckable(True)
        a_mode.setChecked(self._effective_remaining())
        a_col = menu.addAction(tr("Показывать свёрнутые"), self.toggle_show_collapsed)
        a_col.setCheckable(True)
        a_col.setChecked(bool(self.cfg.get("show_collapsed", True)))

    def toggle_percent_mode(self):
        self.cfg["percent_display"] = "used" if self._effective_remaining() else "remaining"
        config.save()
        self._rebuild_view()

    def toggle_show_collapsed(self):
        self.cfg["show_collapsed"] = not bool(self.cfg.get("show_collapsed", True))
        config.save()
        self._rebuild_view()

    def double_click(self):
        self.open_hoversage()

    def wheelEvent(self, event):
        if self._max_scroll <= 0:
            return
        delta = event.angleDelta().y()
        if delta:
            self._scroll = max(0.0, min(self._max_scroll, self._scroll - (delta / 120.0) * 44.0))
            self.update()
            event.accept()

    def click(self, pos):
        if self._hit_refresh is not None and self._hit_refresh.contains(pos):
            self.trigger_cli_refresh()
            return True
        for p_key, rect in self._hit_periods.items():
            if rect.contains(pos):
                self.cfg["period"] = p_key
                config.save()
                self._rebuild_view()
                return True
        if self._hit_mode is not None and self._hit_mode.contains(pos):
            self.toggle_percent_mode()
            return True
        if self._hit_filter is not None and self._hit_filter.contains(pos):
            self.toggle_show_collapsed()
            return True
        for key, rect in self._hit_cards:
            if rect.contains(pos):
                cur = set(self._hs_cfg.get("collapsed_providers") or []) if self._local_collapsed is None else set(self._local_collapsed)
                if key in cur:
                    cur.remove(key)
                else:
                    cur.add(key)
                self._local_collapsed = cur
                self._rebuild_view()
                return True
        return False

    def paintEvent(self, event):
        super().paintEvent(event)
        now_bucket = int(time.time() // 5)
        key = (
            now_bucket,
            round(self._scroll),
            self._refreshing,
            self._hs_version,
            self._effective_period(),
            self._effective_remaining(),
            bool(self.cfg.get("show_collapsed", True)),
            self._view.get("live_count"),
            self._view.get("total_tokens"),
            len(self._view.get("providers") or []),
            tuple((p["key"], p["collapsed"], len(p["bars"])) for p in (self._view.get("providers") or [])),
        )
        self.paint_layer(key, self._content)

    def _card_height(self, prov):
        if prov["collapsed"]:
            return 34.0
        bars = prov["bars"]
        h = 30.0
        if bars:
            h += len(bars) * 26.0 + 2.0
        elif prov["note"] or prov["badge"]:
            h += 18.0
        lt = prov.get("local_tokens")
        if lt and (lt.get("today_tokens") or lt.get("week_tokens") or lt.get("month_tokens")):
            h += 18.0
        return h + 6.0

    def _draw_sparkline(self, p, rect, values, accent, dim):
        if not values:
            return
        peak = max(values)
        n = len(values)
        gap = 2.5
        bw = max(2.0, (rect.width() - gap * (n - 1)) / n)
        for i, val in enumerate(values):
            frac = (val / peak) if peak > 0 else 0.0
            bh = max(2.0, rect.height() * frac)
            x = rect.left() + i * (bw + gap)
            y = rect.bottom() - bh
            p.setPen(Qt.NoPen)
            c = QColor(accent) if i == n - 1 and val > 0 else QColor(dim)
            if i != n - 1:
                c.setAlpha(120 if val > 0 else 55)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, y, bw, bh), 1.2, 1.2)

    def _draw_pill(self, p, rect, label, active, fg, dim, dark, accent):
        p.setPen(QPen(accent if active else QColor(255, 255, 255, 36 if dark else 90), 1.0))
        if active:
            bg = QColor(accent)
            bg.setAlpha(45 if dark else 55)
            p.setBrush(bg)
        else:
            p.setBrush(QColor(255, 255, 255, 14 if dark else 75))
        p.drawRoundedRect(rect, 7, 7)
        kit.text(p, rect, label, fg if active else dim, 10, "Segoe UI Semibold", Qt.AlignCenter)

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        fg, dim, track = kit.ink(self)
        dark = bool(self.dark)
        now_utc = datetime.now(timezone.utc)
        view = self._view
        accent = kit.ACCENT

        x = r.left() + 14
        w = r.width() - 28
        y = r.top() + 12

        # --- Header: logo dot + title + synced version + live chip + refresh ---
        logo_c = QPointF(x + 9, y + 11)
        p.setPen(QPen(kit.RED, 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(logo_c, 7.0, 7.0)
        p.setPen(Qt.NoPen)
        p.setBrush(kit.RED)
        p.drawEllipse(logo_c, 2.6, 2.6)

        kit.text(p, QRectF(x + 22, y, 92, 22), "Hoversage", fg, 15, "Segoe UI Semibold")

        # Refresh button on far right
        ref_rect = QRectF(r.right() - 14 - 22, y, 22, 22)
        self._hit_refresh = ref_rect
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 24 if dark else 110))
        p.drawRoundedRect(ref_rect, 11, 11)
        kit.draw_glyph(p, "reset", ref_rect.center(), accent if self._refreshing else dim)

        # Live chip left of refresh button
        live = int(view.get("live_count") or 0)
        chip_color = kit.GREEN if live > 0 else kit.GRAY
        chip_lbl = tr("{} live").format(live) if live > 0 else tr("offline")
        f_chip = kit.font(10, "Segoe UI Semibold")
        cw = QFontMetricsF(f_chip).horizontalAdvance(chip_lbl) + 20
        chip_rect = QRectF(ref_rect.left() - 6 - cw, y + 1, cw, 20)
        bg_c = QColor(chip_color)
        bg_c.setAlpha(48 if dark else 65)
        p.setPen(Qt.NoPen)
        p.setBrush(bg_c)
        p.drawRoundedRect(chip_rect, 10, 10)
        p.setBrush(chip_color)
        p.drawEllipse(QRectF(chip_rect.left() + 7, chip_rect.center().y() - 3, 6, 6))
        kit.text(p, chip_rect.adjusted(16, 0, -4, 0), chip_lbl,
                 QColor(chip_color).lighter(130) if dark else QColor(chip_color).darker(180),
                 10, "Segoe UI Semibold")

        # Version tag (live-synced from hoversage.exe --version)
        if self._hs_version:
            ver_x = x + 102
            avail = chip_rect.left() - 6 - ver_x
            if avail >= 36:
                kit.text(p, QRectF(ver_x, y + 2, avail, 18), self._hs_version, dim, 10, "Segoe UI Semibold", elide=True)

        y += 28.0
        footer_h = 26.0
        scroll_top = y
        scroll_bottom = r.bottom() - footer_h - 6.0
        viewport = QRectF(x, scroll_top, w, max(20.0, scroll_bottom - scroll_top))

        # --- Measure total scrollable content ---
        show_summary = view.get("show_total_tokens", True) and r.height() >= 280
        summary_h = 74.0 if show_summary else 0.0
        providers = view.get("providers") or []
        card_gap = 7.0
        total_h = (summary_h + (card_gap if show_summary else 0.0)) + sum(
            self._card_height(pr) + card_gap for pr in providers
        )
        if not providers:
            total_h += 56.0
        self._max_scroll = max(0.0, total_h - viewport.height())
        self._scroll = max(0.0, min(self._max_scroll, self._scroll))

        self._hit_periods = {}
        self._hit_cards = []

        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(viewport.adjusted(-2, 0, 2, 0), 8, 8)
        p.setClipPath(clip)

        cy = scroll_top - self._scroll
        sub_bg = QColor(255, 255, 255, 15 if dark else 88)
        sub_rim = QColor(255, 255, 255, 24 if dark else 110)

        # --- Total Tokens Summary Card ---
        if show_summary:
            srect = QRectF(x, cy, w, summary_h)
            if srect.bottom() >= viewport.top() and srect.top() <= viewport.bottom():
                p.setPen(QPen(sub_rim, 1.0))
                p.setBrush(sub_bg)
                p.drawRoundedRect(srect, 11, 11)

                sx, sw = srect.left() + 10, srect.width() - 20
                kit.text(p, QRectF(sx, srect.top() + 6, 110, 12), "TOTAL TOKENS", dim, 9, "Segoe UI Semibold")

                # Period pills (Today / 7d / 30d)
                cur_p = self._effective_period()
                px = srect.right() - 10
                for p_key, p_lbl, pw in (("30d", "30d", 32), ("7d", "7d", 26), ("today", "Today", 40)):
                    prect = QRectF(px - pw, srect.top() + 6, pw, 18)
                    self._draw_pill(p, prect, p_lbl, cur_p == p_key, fg, dim, dark, kit.GREEN)
                    if viewport.intersects(prect):
                        self._hit_periods[p_key] = prect
                    px -= pw + 4

                tot_str = f"{format_tokens(view['total_tokens'])} tok"
                kit.text(p, QRectF(sx, srect.top() + 18, 120, 22), tot_str, fg, 16, "Bahnschrift SemiBold")
                tools_n = view.get("tools_count") or 0
                if tools_n:
                    tw = QFontMetricsF(kit.font(16, "Bahnschrift SemiBold")).horizontalAdvance(tot_str)
                    kit.text(p, QRectF(sx + tw + 6, srect.top() + 21, 74, 16), f"· {tools_n} tools", dim, 10)

                # Segmented contributor share bar
                seg_rect = QRectF(sx, srect.top() + 42, sw, 4.5)
                p.setPen(Qt.NoPen)
                p.setBrush(track)
                p.drawRoundedRect(seg_rect, 2.2, 2.2)
                contribs = view.get("contributors") or []
                tot_v = view["total_tokens"]
                if tot_v > 0 and contribs:
                    cur_x = seg_rect.left()
                    for idx, (_, cval) in enumerate(contribs[:5]):
                        seg_w = max(3.0, seg_rect.width() * (cval / tot_v))
                        if cur_x + seg_w > seg_rect.right():
                            seg_w = max(0.0, seg_rect.right() - cur_x)
                        if seg_w > 0:
                            p.setBrush(SEG_COLORS[idx % len(SEG_COLORS)])
                            p.drawRoundedRect(QRectF(cur_x, seg_rect.top(), seg_w - 1.5, seg_rect.height()), 2.0, 2.0)
                        cur_x += seg_w

                # Top contributor breakdown + 7d sparkline
                if contribs and tot_v > 0:
                    parts = [f"{nm} {round(cv * 100 / tot_v)}%" for nm, cv in contribs[:3] if round(cv * 100 / tot_v) > 0]
                    btext = " · ".join(parts)
                else:
                    btext = tr("Нет активности за период")
                kit.text(p, QRectF(sx, srect.top() + 51, sw - 54, 16), btext, dim, 10, elide=True)
                self._draw_sparkline(p, QRectF(srect.right() - 10 - 46, srect.top() + 51, 46, 15),
                                     view.get("trend_7d") or [], kit.GREEN, dim)
            cy += summary_h + card_gap

        # --- Provider Cards ---
        show_rem = view.get("show_remaining", True)
        if not providers:
            msg = tr("Запусти Hoversage или нажми ↻ для синхронизации.")
            kit.text(p, QRectF(x + 4, cy + 8, w - 8, 40), msg, dim, 12,
                     align=Qt.AlignLeft | Qt.AlignTop)
        else:
            for prov in providers:
                ch = self._card_height(prov)
                crect = QRectF(x, cy, w, ch)
                if crect.bottom() >= viewport.top() and crect.top() <= viewport.bottom():
                    p.setPen(QPen(sub_rim, 1.0))
                    p.setBrush(sub_bg)
                    p.drawRoundedRect(crect, 11, 11)

                    px0, pw = crect.left() + 10, crect.width() - 20
                    py = crect.top() + 7

                    # Header hitbox (click to collapse/expand)
                    hdr_rect = QRectF(crect.left(), crect.top(), crect.width(), 28)
                    if viewport.intersects(hdr_rect):
                        self._hit_cards.append((prov["key"], hdr_rect))

                    # Chevron + status dot
                    chev = "›" if prov["collapsed"] else "⌄"
                    kit.text(p, QRectF(px0 - 2, py, 10, 18), chev, dim, 11, align=Qt.AlignCenter)
                    st = prov["status"]
                    dot_c = kit.GREEN if st == "connected" else kit.RED if st == "rate_limited" else kit.AMBER if st == "stale" else kit.GRAY
                    p.setPen(Qt.NoPen)
                    p.setBrush(dot_c)
                    p.drawEllipse(QRectF(px0 + 11, py + 6, 6, 6))

                    # Provider name
                    name_x = px0 + 22
                    right_limit = crect.right() - 10
                    if prov["badge"]:
                        bf = kit.font(9, "Segoe UI Semibold")
                        bw = QFontMetricsF(bf).horizontalAdvance(prov["badge"]) + 10
                        brect = QRectF(right_limit - bw, py + 2, bw, 15)
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(255, 255, 255, 22 if dark else 100))
                        p.drawRoundedRect(brect, 5, 5)
                        kit.text(p, brect, prov["badge"], fg, 9, "Segoe UI Semibold", Qt.AlignCenter)
                        right_limit = brect.left() - 5

                    name_w = max(40.0, right_limit - name_x)
                    plan_str = prov["plan"]
                    if plan_str:
                        nf = kit.font(12, "Segoe UI Semibold")
                        nw = min(name_w - 36, QFontMetricsF(nf).horizontalAdvance(prov["name"]) + 4)
                        kit.text(p, QRectF(name_x, py, max(30.0, nw), 18), prov["name"], fg, 12, "Segoe UI Semibold", elide=True)
                        pf = kit.font(9, "Segoe UI Semibold")
                        plw = min(54.0, QFontMetricsF(pf).horizontalAdvance(plan_str) + 10)
                        plrect = QRectF(name_x + max(30.0, nw) + 5, py + 2, plw, 15)
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(255, 255, 255, 20 if dark else 95))
                        p.drawRoundedRect(plrect, 5, 5)
                        kit.text(p, plrect, plan_str, dim, 9, "Segoe UI Semibold", Qt.AlignCenter, elide=True)
                    else:
                        kit.text(p, QRectF(name_x, py, name_w, 18), prov["name"], fg, 12, "Segoe UI Semibold", elide=True)

                    if not prov["collapsed"]:
                        by = py + 22.0
                        bars = prov["bars"]
                        if bars:
                            for b in bars:
                                used = float(b.get("used_percent") or 0.0)
                                rem = max(0.0, min(100.0, 100.0 - used))
                                shown = rem if show_rem else max(0.0, min(100.0, used))
                                pct_txt = f"{format_percent(shown)}% {'left' if show_rem else 'used'}"
                                extras = []
                                if b.get("detail"):
                                    extras.append(str(b["detail"]))
                                rst = format_reset(b.get("resets_at"), now_utc)
                                if rst:
                                    extras.append(rst)
                                right_txt = " · ".join([pct_txt] + extras)
                                bc = bar_color(used)
                                val_c = kit.RED if used >= 95.0 else fg

                                kit.text(p, QRectF(px0, by, pw * 0.45, 14), str(b.get("label") or ""), dim, 10, elide=True)
                                kit.text(p, QRectF(px0 + pw * 0.38, by, pw * 0.62, 14), right_txt, val_c, 10,
                                         "Segoe UI Semibold", Qt.AlignRight | Qt.AlignVCenter, elide=True)

                                bar_rect = QRectF(px0, by + 16, pw, 5.0)
                                kit.bar(p, bar_rect, shown / 100.0, bc, track)
                                pace = pace_position(b, now_utc, show_rem)
                                if pace is not None:
                                    tx = bar_rect.left() + bar_rect.width() * pace
                                    p.setPen(QPen(QColor(255, 255, 255, 175 if dark else 190), 1.4))
                                    p.drawLine(QPointF(tx, bar_rect.top() - 1.5), QPointF(tx, bar_rect.bottom() + 1.5))
                                by += 26.0
                        elif prov["note"]:
                            kit.text(p, QRectF(px0, by, pw, 15), prov["note"], dim, 10, elide=True)
                            by += 18.0

                        lt = prov.get("local_tokens")
                        if lt and (lt.get("today_tokens") or lt.get("week_tokens") or lt.get("month_tokens")):
                            tok_line = (
                                f"Today {format_tokens(lt.get('today_tokens'))} · "
                                f"7d {format_tokens(lt.get('week_tokens'))} · "
                                f"30d {format_tokens(lt.get('month_tokens'))}"
                            )
                            kit.text(p, QRectF(px0, by + 1, pw - 44, 14), tok_line, dim, 9, elide=True)
                            self._draw_sparkline(p, QRectF(crect.right() - 10 - 38, by + 2, 38, 12),
                                                 prov.get("spark") or [], kit.GREEN, dim)
                cy += ch + card_gap

        p.restore()

        # --- Subtle scrollbar indicator ---
        if self._max_scroll > 0:
            sb_h = max(24.0, viewport.height() * (viewport.height() / max(1.0, total_h)))
            sb_y = viewport.top() + (viewport.height() - sb_h) * (self._scroll / self._max_scroll)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 55 if dark else 95))
            p.drawRoundedRect(QRectF(r.right() - 7, sb_y, 3.0, sb_h), 1.5, 1.5)

        # --- Bottom Footer ---
        fy = r.bottom() - footer_h
        sync_lbl = tr("Обновляю…") if self._refreshing else tr("Синхр. {}").format(
            format_synced_ago(view.get("updated_at"), now_utc)
        )
        kit.text(p, QRectF(x, fy, w - 110, 20), sync_lbl, dim, 10, elide=True)

        mode_rect = QRectF(r.right() - 14 - 48, fy + 1, 48, 18)
        self._hit_mode = mode_rect
        self._draw_pill(p, mode_rect, "% Left" if show_rem else "% Used", False, fg, dim, dark, accent)

        flt_rect = QRectF(mode_rect.left() - 5 - 46, fy + 1, 46, 18)
        self._hit_filter = flt_rect
        show_col = bool(self.cfg.get("show_collapsed", True))
        self._draw_pill(p, flt_rect, "All" if show_col else "Open", not show_col, fg, dim, dark, accent)
