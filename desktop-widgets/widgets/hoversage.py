"""Hoversage: 1:1 native Hoversage desktop widget, live-synced with Hoversage data, config, and version."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import math
import os
import shutil
import subprocess
import threading
import time

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen

import applog
from core import DesktopWidget, activity, config, grid
from lang import tr

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HOVERSAGE_REPO_EXE = r"C:\Documents\Github Repos\My Projects\hoversage\target\release\hoversage.exe"
STATUS_LIVE = {"connected", "rate_limited"}

# Matches Hoversage src/types.rs ProviderId::all() default ordering.
PROVIDER_ORDER = (
    "claude", "codex", "antigravity", "copilot", "gemini_cli", "kiro", "cline",
    "mistral_vibe", "opencode", "kilo", "cursor", "openrouter", "deepseek",
    "roo_code", "moonshot", "siliconflow", "zai", "synthetic", "novita",
    "venice", "nanogpt", "chutes", "minimax", "requesty", "hyperbolic",
)
PROVIDER_RANK = {pid: i for i, pid in enumerate(PROVIDER_ORDER)}

# Exact palettes from Hoversage src/ui/theme.rs
ACCENT_DARK = {
    "sage":   (QColor(16, 232, 138),  QColor(16, 232, 138),  QColor(16, 232, 138, 36)),
    "cyan":   (QColor(34, 211, 238),  QColor(56, 224, 248),  QColor(34, 211, 238, 36)),
    "cobalt": (QColor(96, 165, 250),  QColor(130, 186, 255), QColor(96, 165, 250, 38)),
    "amber":  (QColor(245, 158, 11),  QColor(251, 191, 36),  QColor(245, 158, 11, 36)),
    "coral":  (QColor(251, 113, 133), QColor(253, 138, 154), QColor(251, 113, 133, 38)),
    "mono":   (QColor(228, 228, 234), QColor(244, 244, 248), QColor(255, 255, 255, 30)),
}
ACCENT_LIGHT = {
    "sage":   (QColor(5, 150, 105),  QColor(5, 112, 79),  QColor(5, 150, 105, 31)),
    "cyan":   (QColor(8, 145, 178),  QColor(12, 104, 130), QColor(8, 145, 178, 31)),
    "cobalt": (QColor(37, 99, 235),  QColor(29, 78, 216),  QColor(37, 99, 235, 28)),
    "amber":  (QColor(217, 119, 6),  QColor(146, 64, 14),  QColor(217, 119, 6, 31)),
    "coral":  (QColor(225, 29, 72),  QColor(176, 18, 54),  QColor(225, 29, 72, 28)),
    "mono":   (QColor(28, 28, 34),   QColor(18, 18, 22),   QColor(18, 18, 22, 23)),
}


def hs_palette(hs_cfg, dark):
    cfg = hs_cfg if isinstance(hs_cfg, dict) else {}
    accent_name = str(cfg.get("accent") or "sage").lower()
    is_light = not dark
    acc, acc_txt, acc_bg = (ACCENT_LIGHT if is_light else ACCENT_DARK).get(
        accent_name, (ACCENT_LIGHT if is_light else ACCENT_DARK)["sage"]
    )
    if is_light:
        return {
            "dark": False,
            "card": QColor(255, 255, 255, 105),
            "border": QColor(26, 36, 55, 36),
            "divider": QColor(26, 36, 55, 30),
            "track": QColor(26, 36, 55, 32),
            "pill_bg": QColor(26, 36, 55, 18),
            "btn_bg": QColor(255, 255, 255, 84),
            "text": QColor(18, 20, 26),
            "secondary": QColor(36, 42, 55),
            "muted": QColor(54, 60, 73),
            "accent": acc,
            "accent_text": acc_txt,
            "accent_bg": acc_bg,
            "warn": QColor(217, 119, 6),
            "danger": QColor(220, 38, 38),
            "scrollbar": QColor(36, 45, 65, 85),
        }
    return {
        "dark": True,
        "card": QColor(8, 12, 22, 79),
        "border": QColor(255, 255, 255, 34),
        "divider": QColor(255, 255, 255, 29),
        "track": QColor(255, 255, 255, 32),
        "pill_bg": QColor(255, 255, 255, 20),
        "btn_bg": QColor(255, 255, 255, 17),
        "text": QColor(250, 250, 251),
        "secondary": QColor(216, 220, 230),
        "muted": QColor(177, 184, 199),
        "accent": acc,
        "accent_text": acc_txt,
        "accent_bg": acc_bg,
        "warn": QColor(245, 158, 11),
        "danger": QColor(248, 113, 113),
        "scrollbar": QColor(230, 233, 255, 85),
    }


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
    try:
        return dt.astimezone(timezone.utc)
    except OverflowError:
        return None


def _token_count(count):
    try:
        return max(0, int(count or 0))
    except (ValueError, TypeError, OverflowError):
        return 0


def format_tokens(count):
    n = _token_count(count)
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
        return "no data"
    secs = max(0, int((now_utc - ts_utc).total_seconds()))
    if secs < 5:
        return "just now"
    if secs < 60:
        return f"{secs}s ago"
    mins = secs // 60
    if mins < 60:
        return f"{mins}m ago"
    hours = mins // 60
    return f"{hours}h ago"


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
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(win) or win <= 0:
        return None
    rem = (dt - now_utc).total_seconds()
    if rem <= 0 or rem > win:
        return None
    frac_left = rem / win
    pos = frac_left if show_remaining else (1.0 - frac_left)
    return max(0.02, min(0.98, pos))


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


def _keys(values):
    return {v for v in values if isinstance(v, str)} if isinstance(values, list) else set()


def _quota_bars(values):
    if not isinstance(values, list):
        return
    for bar in values:
        if not isinstance(bar, dict):
            continue
        try:
            used = float(bar.get("used_percent") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(used):
            yield {**bar, "used_percent": used}


def build_view_model(raw_snaps, hs_cfg, daily_data, period="today", show_remaining=True,
                     local_collapsed=None, sort_override=None, compact=False):
    """Build sorted provider list and token summary matching Hoversage's exact defaults and config."""
    snaps, updated_at = normalize_snapshots(raw_snaps)
    hs_cfg = hs_cfg if isinstance(hs_cfg, dict) else {}
    daily_data = daily_data if isinstance(daily_data, dict) else {}

    hidden_pids = _keys(hs_cfg.get("hidden_providers"))
    hidden_accts = _keys(hs_cfg.get("hidden_accounts"))
    pinned = _keys(hs_cfg.get("pinned_accounts"))
    nicknames = hs_cfg.get("account_nicknames") if isinstance(hs_cfg.get("account_nicknames"), dict) else {}
    cfg_collapsed = _keys(hs_cfg.get("collapsed_providers"))
    collapsed = set(cfg_collapsed) if local_collapsed is None else set(local_collapsed)
    show_disc = bool(hs_cfg.get("show_disconnected", False))
    sort_order = str(sort_override or hs_cfg.get("sort_order") or "default").lower()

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
        visible.append((key, {**s, "bars": list(_quota_bars(s.get("bars")))}))

    def _peak_used(s):
        return max((bar["used_percent"] for bar in s["bars"]), default=-1.0)

    def _sort_key(pair):
        key, s = pair
        pid = str(s.get("id") or "")
        is_pin = 0 if key in pinned else 1
        is_col = 1 if key in collapsed else 0
        rank = PROVIDER_RANK.get(pid, 999)
        name = display_name(s, nicknames).lower()
        # Keep primary account (no account_id) before secondary accounts for the same provider.
        sub_rank = 0 if not s.get("account_id") else 1
        if sort_order in ("name", "alpha", "alphabetical"):
            return (is_pin, is_col, name, key)
        if sort_order in ("usage", "most_used", "hot", "remaining", "least_left"):
            return (is_pin, is_col, -_peak_used(s), rank, sub_rank, name, key)
        return (is_pin, is_col, rank, sub_rank, name, key)

    visible.sort(key=_sort_key)

    today_dt = datetime.now().date()
    last7_keys = [(today_dt - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    days_map = daily_data.get("days") if isinstance(daily_data.get("days"), dict) else {}
    accts_map = daily_data.get("accounts") if isinstance(daily_data.get("accounts"), dict) else {}
    trend_7d = [_token_count(days_map.get(d)) for d in last7_keys]

    contrib = []
    total_tokens = 0
    tools_with_tokens = 0
    field = {"today": "today_tokens", "7d": "week_tokens", "30d": "month_tokens"}.get(period, "today_tokens")
    for key, s in visible:
        lt = s.get("local_tokens") if isinstance(s.get("local_tokens"), dict) else None
        if not lt:
            continue
        t_val = _token_count(lt.get(field))
        tools_with_tokens += 1
        if t_val > 0:
            total_tokens += t_val
            contrib.append((short_label(s, nicknames), t_val))
    contrib.sort(key=lambda x: -x[1])

    providers_out = []
    for key, s in visible:
        is_col = True if compact else (key in collapsed)
        acct_days = accts_map.get(key) if isinstance(accts_map.get(key), dict) else {}
        spark = [_token_count(acct_days.get(d)) for d in last7_keys]
        providers_out.append({
            "key": key,
            "id": str(s.get("id") or ""),
            "name": display_name(s, nicknames),
            "status": str(s.get("status") or "not_detected").lower(),
            "plan": str(s.get("plan") or ""),
            "badge": str(s.get("badge") or ""),
            "note": str(s.get("note") or ""),
            "bars": s["bars"],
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
        "sort_order": sort_order,
    }


@lru_cache(maxsize=64)
def _font(size, family="Segoe UI", bold=False):
    f = QFont(family)
    f.setPixelSize(size)
    if bold:
        f.setBold(True)
    return f


@lru_cache(maxsize=64)
def _fm(size, family="Segoe UI", bold=False):
    return QFontMetricsF(_font(size, family, bold))


@lru_cache(maxsize=512)
def _advance(text, size, family="Segoe UI", bold=False):
    return _fm(size, family, bold).horizontalAdvance(text)


@lru_cache(maxsize=512)
def _elide(text, size, family, bold, width_px):
    return _fm(size, family, bold).elidedText(text, Qt.ElideRight, width_px)


def _draw_text(p, rect, text, color, size=12, family="Segoe UI", bold=False,
               align=Qt.AlignLeft | Qt.AlignVCenter, elide=False):
    f = _font(size, family, bold)
    p.setFont(f)
    p.setPen(color)
    if elide:
        text = _elide(text, size, family, bold, int(rect.width()))
    p.drawText(rect, align, text)


def _draw_provider_icon(p, pid, cx, cy, color):
    """Crisp monochrome vector glyph matching Hoversage's provider icons."""
    p.save()
    p.setPen(QPen(color, 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    if pid == "claude":
        # 8-ray starburst
        for i in range(4):
            a = i * math.pi / 4.0
            r = 5.4 if i % 2 == 0 else 4.6
            p.drawLine(QPointF(cx - math.cos(a) * r, cy - math.sin(a) * r),
                       QPointF(cx + math.cos(a) * r, cy + math.sin(a) * r))
    elif pid == "codex":
        # Hexagon with inner chevron/triangle
        pts = [QPointF(cx + 5.6 * math.cos(math.radians(60 * i - 90)),
                       cy + 5.6 * math.sin(math.radians(60 * i - 90))) for i in range(6)]
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
        p.drawPolyline([QPointF(cx - 2.4, cy + 1.8), QPointF(cx, cy - 2.3), QPointF(cx + 2.4, cy + 1.8)])
    elif pid == "antigravity":
        # Orbiting A / delta
        p.drawPolyline([QPointF(cx - 4.4, cy + 4.4), QPointF(cx, cy - 4.8), QPointF(cx + 4.4, cy + 4.4)])
        p.drawArc(QRectF(cx - 5.5, cy - 1.5, 11.0, 5.2), 190 * 16, 160 * 16)
    elif pid == "copilot":
        # Rounded visor + two eyes
        p.drawRoundedRect(QRectF(cx - 5.5, cy - 3.6, 11.0, 7.2), 3.0, 3.0)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx - 2.0, cy), 1.1, 1.4)
        p.drawEllipse(QPointF(cx + 2.0, cy), 1.1, 1.4)
    elif pid == "kiro":
        # Diamond spark
        path = QPainterPath(QPointF(cx, cy - 5.4))
        for pt in (QPointF(cx + 4.6, cy), QPointF(cx, cy + 5.4), QPointF(cx - 4.6, cy)):
            path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
    else:
        # Clean rounded square with center dot for any other / future provider
        p.drawRoundedRect(QRectF(cx - 4.6, cy - 4.6, 9.2, 9.2), 2.4, 2.4)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, cy), 1.4, 1.4)
    p.restore()


class HoversageWidget(DesktopWidget):
    key = "hoversage"
    title = "Hoversage"
    description = tr("Все AI-провайдеры, лимиты и токены из Hoversage")
    SHAPES = {
        "default": (tr("Обычный"), grid(2, 4)),
        "compact": (tr("Компактный"), grid(2, 3)),
        "wide": (tr("Широкий"), grid(3, 4)),
    }

    _version_ready = Signal(object)
    _refresh_ready = Signal(object)

    def __init__(self, **kw):
        super().__init__(**kw)
        if self.cfg.get("shape") != self.shape():
            self.cfg["shape"] = "default"
        self.cfg.setdefault("period", None)
        self.cfg.setdefault("percent_display", None)
        self.cfg.setdefault("sort_order", None)
        self.cfg.setdefault("compact", False)
        self.apply_shape()

        self._raw_snaps = {}
        self._hs_cfg = {}
        self._daily = {}
        self._file_sigs = {}
        self._exe_path = None
        self._exe_sig = None
        self._hs_version = ""
        self._refreshing = False
        self._spin_angle = 0.0
        self._spin_timer = QTimer(self, interval=33, timeout=self._spin_step)
        self._hovered = None
        self.setMouseTracking(True)
        self._scroll = 0.0
        self._max_scroll = 0.0
        self._wheel = QVariantAnimation(self)
        self._wheel.setDuration(140)
        self._wheel.setEasingCurve(QEasingCurve.OutCubic)
        self._wheel.valueChanged.connect(self._scroll_to)
        self._local_collapsed = None
        self._hit_refresh = None
        self._hit_open = None
        self._hit_periods = {}
        self._hit_sort = None
        self._hit_compact = None
        self._hit_mode = None
        self._hit_cards = []
        self._view = build_view_model({}, {}, {})

        self._version_ready.connect(self._on_version)
        self._refresh_ready.connect(self._on_refresh_done)

        self._load_files(force=True)
        # Catalog previews are marked immediately after construction.
        QTimer.singleShot(0, self, self._start_sync)

        self.poll_timer = QTimer(self, interval=2000, timeout=self._poll)
        self.poll_timer.start()

    def _start_sync(self):
        if getattr(self, "preview", False):
            self.poll_timer.stop()
            return
        self._check_binary_version()
        if not self._raw_snaps:
            self.trigger_cli_refresh()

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
        self._layer_key = None
        self._view = build_view_model(
            self._raw_snaps,
            self._hs_cfg,
            self._daily,
            period=self._effective_period(),
            show_remaining=self._effective_remaining(),
            local_collapsed=self._local_collapsed,
            sort_override=self.cfg.get("sort_order"),
            compact=bool(self.cfg.get("compact", False)),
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
                data = _read_json(path)
                valid = isinstance(data, dict) or (fname == "last_good.json" and isinstance(data, list))
                if not valid:
                    continue  # Retry incomplete writes without dropping the last good view.
                if fname == "config.json" and data != self._hs_cfg:
                    self._local_collapsed = None
                self._file_sigs[fname] = sig
                setattr(self, attr, data)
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
                self._version_ready.emit((path, sig, ver))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_version(self, result):
        path, sig, ver = result
        if (path, sig) != (self._exe_path, self._exe_sig):
            return
        if ver != self._hs_version:
            self._hs_version = ver
            self.update()

    def _poll(self):
        if activity.paused(self):
            return
        changed = self._load_files(force=False)
        self._check_binary_version()
        if not changed and self._view.get("updated_at") is not None:
            ago = format_synced_ago(self._view.get("updated_at"), datetime.now(timezone.utc))
            if ago != getattr(self, "_last_ago", None):
                self._last_ago = ago
                self.update()

    def trigger_cli_refresh(self):
        if self._refreshing:
            return
        exe = find_hoversage_exe()
        if not exe:
            self._load_files(force=True)
            return
        self._refreshing = True
        self._spin_angle = 0.0
        self._spin_timer.start()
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
        self._spin_timer.stop()
        self._spin_angle = 0.0
        self._load_files()
        if isinstance(payload, dict) and isinstance(payload.get("providers"), list):
            _, incoming = normalize_snapshots(payload)
            current = self._view.get("updated_at")
            if not current or (incoming and incoming >= current):
                self._raw_snaps = payload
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
        a_cmp = menu.addAction(tr("Показывать свёрнутые"), self.toggle_show_collapsed)
        a_cmp.setCheckable(True)
        a_cmp.setChecked(bool(self.cfg.get("compact", False)))

    def toggle_percent_mode(self):
        self.cfg["percent_display"] = "used" if self._effective_remaining() else "remaining"
        config.save()
        self._rebuild_view()

    def toggle_show_collapsed(self):
        self.cfg["compact"] = not bool(self.cfg.get("compact", False))
        config.save()
        self._rebuild_view()

    def cycle_sort(self):
        order = ("default", "usage", "name")
        cur = self._view["sort_order"]
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "usage"
        self.cfg["sort_order"] = nxt
        config.save()
        self._rebuild_view()

    def double_click(self):
        self.open_hoversage()

    def _scroll_to(self, offset):
        self._scroll = max(0.0, min(self._max_scroll, offset))
        self.update()

    def wheelEvent(self, event):
        pixels, angle = event.pixelDelta().y(), event.angleDelta().y()
        if self._max_scroll <= 0 or not (pixels or angle):
            event.ignore()
            return
        start = self._wheel.endValue() if self._wheel.state() == QVariantAnimation.Running else self._scroll
        self._wheel.stop()
        if pixels:
            self._scroll_to(self._scroll - pixels / self.scale())
        else:
            end = max(0.0, min(self._max_scroll, start - angle * 52.0 / 120.0))
            self._wheel.setStartValue(self._scroll)
            self._wheel.setEndValue(end)
            self._wheel.start()
        event.accept()

    def click(self, pos):
        if self._hit_refresh is not None and self._hit_refresh.contains(pos):
            self.trigger_cli_refresh()
            return True
        if self._hit_open is not None and self._hit_open.contains(pos):
            self.open_hoversage()
            return True
        for p_key, rect in self._hit_periods.items():
            if rect.contains(pos):
                self.cfg["period"] = p_key
                config.save()
                self._rebuild_view()
                return True
        if self._hit_sort is not None and self._hit_sort.contains(pos):
            self.cycle_sort()
            return True
        if self._hit_compact is not None and self._hit_compact.contains(pos):
            self.toggle_show_collapsed()
            return True
        if self._hit_mode is not None and self._hit_mode.contains(pos):
            self.toggle_percent_mode()
            return True
        for key, rect in self._hit_cards:
            if rect.contains(pos):
                compact = self.cfg.get("compact")
                if compact:
                    self.cfg["compact"] = False
                    config.save()
                cur = (_keys(self._hs_cfg.get("collapsed_providers")) if self._local_collapsed is None
                       else set(self._local_collapsed))
                if compact or key in cur:
                    cur.discard(key)
                else:
                    cur.add(key)
                self._local_collapsed = cur
                self._rebuild_view()
                return True
        return False

    def _spin_step(self):
        if not self._refreshing or not self.isVisible():
            self._spin_timer.stop()
            return
        self._spin_angle = (self._spin_angle + 12.0) % 360.0
        self.update()

    def _hit_target(self, pos):
        if self._hit_refresh is not None and self._hit_refresh.contains(pos):
            return "refresh"
        if self._hit_open is not None and self._hit_open.contains(pos):
            return "open"
        for p_key, rect in self._hit_periods.items():
            if rect.contains(pos):
                return ("period", p_key)
        if self._hit_sort is not None and self._hit_sort.contains(pos):
            return "sort"
        if self._hit_compact is not None and self._hit_compact.contains(pos):
            return "compact"
        if self._hit_mode is not None and self._hit_mode.contains(pos):
            return "mode"
        for key, rect in self._hit_cards:
            if rect.contains(pos):
                return ("card", key)
        return None

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self._drag is not None:
            return
        hit = self._hit_target(event.position() / self.scale())
        if hit != self._hovered:
            self._hovered = hit
            self.setCursor(Qt.PointingHandCursor if hit is not None else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self._hovered is not None:
            self._hovered = None
            self.unsetCursor()
            self.update()

    def closeEvent(self, event):
        self._spin_timer.stop()
        super().closeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        # Draw text on physical pixel boundaries even during smooth scroll.
        density = self.scale() * self.devicePixelRatioF()
        spin_step = int(self._spin_angle // 12) if self._refreshing else 0
        key = (int(time.time() // 5), round(self._scroll * density), self._refreshing, spin_step,
               self._hs_version, self._hovered)
        self.paint_layer(key, self._content)

    def _card_height(self, prov):
        if prov["collapsed"]:
            return 40.0
        bars = prov["bars"]
        h = 36.0
        if bars:
            h += len(bars) * 35.0 + 2.0
        elif prov["note"]:
            h += 22.0
        lt = prov.get("local_tokens")
        if lt and (lt.get("today_tokens") or lt.get("week_tokens") or lt.get("month_tokens")):
            h += 22.0
        return h + 8.0

    def _draw_sparkline(self, p, rect, values, accent, muted):
        if not values:
            return
        peak = max(values)
        n = len(values)
        gap = 3.0
        bw = max(2.2, (rect.width() - gap * (n - 1)) / n)
        for i, val in enumerate(values):
            frac = (val / peak) if peak > 0 else 0.0
            bh = max(2.0, rect.height() * frac)
            x = rect.left() + i * (bw + gap)
            y = rect.bottom() - bh
            p.setPen(Qt.NoPen)
            if i == n - 1 and val > 0:
                halo = QColor(accent)
                halo.setAlpha(60)
                p.setBrush(halo)
                p.drawRoundedRect(QRectF(x - 1.2, y - 1.2, bw + 2.4, bh + 2.4), 2.0, 2.0)
                c = QColor(accent)
            else:
                c = QColor(muted)
                c.setAlpha(155 if val > 0 else 75)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, y, bw, bh), 1.2, 1.2)

    def _draw_footer_btn(self, p, rect, label, active, pal, hovered=False):
        if active:
            pen_c = pal["accent"]
            bg_c = QColor(pal["accent_bg"])
            if hovered:
                bg_c.setAlpha(min(255, bg_c.alpha() + 26))
        else:
            pen_c = QColor(pal["secondary"]) if hovered else pal["border"]
            if hovered:
                pen_c.setAlpha(100)
            bg_c = QColor(pal["btn_bg"])
            if hovered:
                bg_c.setAlpha(min(255, bg_c.alpha() + (26 if pal["dark"] else 55)))
        p.setPen(QPen(pen_c, 1.0))
        p.setBrush(bg_c)
        p.drawRoundedRect(rect, 7, 7)
        _draw_text(p, rect, label, pal["accent_text"] if active else (pal["text"] if hovered else pal["secondary"]),
                   11, "Segoe UI Semibold", False, Qt.AlignCenter)

    @staticmethod
    def _draw_subcard(p, rect, pal, alert=False, hovered=False):
        border = QColor(pal["danger"]) if alert else QColor(pal["border"])
        if alert:
            border.setAlpha(82 if pal["dark"] else 105)
        elif hovered:
            border = QColor(pal["secondary"])
            border.setAlpha(72 if pal["dark"] else 88)
        bg = QColor(pal["card"])
        if hovered:
            bg.setAlpha(min(255, bg.alpha() + (22 if pal["dark"] else 28)))
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 10, 10)
        # Subtle etched-glass inner top highlight line
        sheen = QColor(255, 255, 255, (30 if hovered else 20) if pal["dark"] else (120 if hovered else 90))
        p.setPen(QPen(sheen, 1.0))
        p.drawLine(QPointF(rect.left() + 10.0, rect.top() + 1.0), QPointF(rect.right() - 10.0, rect.top() + 1.0))

    def _content(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.card())
        pal = hs_palette(self._hs_cfg, self.dark)
        now_utc = datetime.now(timezone.utc)
        view = self._view

        # The shared glass, bevel and rim stay visible around the content.
        x = r.left() + 18.0
        w = r.width() - 36.0
        hdr_h = 48.0
        ftr_h = 44.0

        # --- Header ---
        hy = r.top()
        cy_hdr = hy + hdr_h / 2.0

        # Signature Hoversage target logo badge
        logo_c = QPointF(x + 12.0, cy_hdr)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(239, 68, 68, 42))
        p.drawEllipse(logo_c, 12.0, 12.0)
        p.setPen(QPen(QColor("#EF4444"), 2.1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(logo_c, 7.2, 7.2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EF4444"))
        p.drawEllipse(logo_c, 2.7, 2.7)

        _draw_text(p, QRectF(x + 30.0, hy, 100, hdr_h), "Hoversage", pal["text"], 16, "Segoe UI Semibold")

        # Emerald "14 live" pill (no dot inside, matching original Hoversage)
        live = int(view.get("live_count") or 0)
        live_lbl = f"{live} live" if live > 0 else "offline"
        lw = _advance(live_lbl, 11, "Segoe UI Semibold") + 18.0
        live_rect = QRectF(x + 118.0, cy_hdr - 10.5, lw, 21.0)
        p.setPen(Qt.NoPen)
        p.setBrush(pal["accent_bg"] if live > 0 else pal["pill_bg"])
        p.drawRoundedRect(live_rect, 10.5, 10.5)
        _draw_text(p, live_rect, live_lbl, pal["accent_text"] if live > 0 else pal["muted"],
                   11, "Segoe UI Semibold", False, Qt.AlignCenter)

        # Right-side clean outline icons: Open Hoversage + Refresh
        open_rect = QRectF(x + w - 24.0, cy_hdr - 12.0, 24.0, 24.0)
        ref_rect = QRectF(open_rect.left() - 8.0 - 24.0, cy_hdr - 12.0, 24.0, 24.0)
        self._hit_open = open_rect
        self._hit_refresh = ref_rect

        for tag, btn_r in (("refresh", ref_rect), ("open", open_rect)):
            if self._hovered == tag:
                p.setPen(Qt.NoPen)
                p.setBrush(pal["pill_bg"])
                p.drawRoundedRect(btn_r.adjusted(-2.0, -2.0, 2.0, 2.0), 7.0, 7.0)

        # Refresh arrow icon (outline, spins smoothly while refreshing)
        rc = ref_rect.center()
        p.save()
        p.translate(rc)
        if self._refreshing:
            p.rotate(self._spin_angle)
        ref_col = pal["accent"] if self._refreshing else (pal["text"] if self._hovered == "refresh" else pal["secondary"])
        p.setPen(QPen(ref_col, 1.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(-6.0, -6.0, 12.0, 12.0), 45 * 16, 285 * 16)
        p.drawPolyline([QPointF(1.5, -8.2), QPointF(5.2, -5.2), QPointF(1.8, -2.6)])
        p.restore()

        # Open external app icon (square + diagonal arrow)
        oc = open_rect.center()
        open_col = pal["text"] if self._hovered == "open" else pal["secondary"]
        p.setPen(QPen(open_col, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(oc.x() - 5.5, oc.y() - 4.5, 9.5, 9.5), 2.0, 2.0)
        p.drawLine(QPointF(oc.x() - 0.5, oc.y() + 0.5), QPointF(oc.x() + 5.5, oc.y() - 5.5))
        p.drawPolyline([QPointF(oc.x() + 1.8, oc.y() - 5.5), QPointF(oc.x() + 5.5, oc.y() - 5.5), QPointF(oc.x() + 5.5, oc.y() - 1.8)])

        # Subtle synced version next to live pill if space allows
        if self._hs_version:
            vx = live_rect.right() + 8.0
            vw = ref_rect.left() - 8.0 - vx
            if vw >= 38.0:
                _draw_text(p, QRectF(vx, hy, vw, hdr_h), self._hs_version, pal["secondary"], 10, "Segoe UI", elide=True)

        # Header divider
        p.setPen(QPen(pal["divider"], 1.0))
        p.drawLine(QPointF(x, hy + hdr_h), QPointF(x + w, hy + hdr_h))

        # --- Scrollable Viewport ---
        scroll_top = hy + hdr_h + 10.0
        scroll_bottom = r.bottom() - ftr_h - 6.0
        viewport = QRectF(x, scroll_top, w, max(20.0, scroll_bottom - scroll_top))

        show_summary = view.get("show_total_tokens", True) and r.height() >= 300
        summary_h = 104.0 if show_summary else 0.0
        providers = view.get("providers") or []
        card_gap = 10.0
        total_h = (summary_h + (card_gap if show_summary else 0.0)) + sum(
            self._card_height(pr) + card_gap for pr in providers
        )
        if not providers:
            total_h += 64.0
        else:
            total_h -= card_gap
        self._max_scroll = max(0.0, total_h - viewport.height())
        self._scroll = max(0.0, min(self._max_scroll, self._scroll))

        self._hit_periods = {}
        self._hit_cards = []

        p.save()
        clip = QPainterPath()
        clip.addRect(viewport.adjusted(-1, -0.5, 1, 0.5))
        p.setClipPath(clip)

        density = self.scale() * self.devicePixelRatioF()
        cy = round((scroll_top - self._scroll) * density) / density
        cw_card = viewport.width()

        # --- Total Tokens Summary Card ---
        if show_summary:
            srect = QRectF(x, cy, cw_card, summary_h)
            if srect.bottom() >= viewport.top() and srect.top() <= viewport.bottom():
                self._draw_subcard(p, srect, pal)

                sx, sw = srect.left() + 14.0, srect.width() - 28.0
                _draw_text(p, QRectF(sx, srect.top() + 10.0, 120, 14), "TOTAL TOKENS", pal["muted"], 10, "Segoe UI Semibold")

                # Unified segmented pill container (Today | 7d | 30d)
                cur_p = self._effective_period()
                seg_w = 118.0
                seg_box = QRectF(srect.right() - 14.0 - seg_w, srect.top() + 10.0, seg_w, 26.0)
                p.setPen(QPen(pal["border"], 1.0))
                p.setBrush(pal["pill_bg"])
                p.drawRoundedRect(seg_box, 8, 8)
                px = seg_box.left() + 2.0
                for p_key, p_lbl, pw in (("today", "Today", 46.0), ("7d", "7d", 32.0), ("30d", "30d", 36.0)):
                    prect = QRectF(px, seg_box.top() + 2.0, pw, seg_box.height() - 4.0)
                    active = cur_p == p_key
                    hov = self._hovered == ("period", p_key)
                    if active:
                        p.setPen(QPen(pal["accent"], 1.2))
                        p.setBrush(pal["accent_bg"])
                        p.drawRoundedRect(prect, 6, 6)
                    elif hov:
                        p.setPen(Qt.NoPen)
                        p.setBrush(pal["btn_bg"])
                        p.drawRoundedRect(prect, 6, 6)
                    _draw_text(p, prect, p_lbl,
                               pal["accent_text"] if active else (pal["text"] if hov else pal["muted"]),
                               11, "Segoe UI Semibold", False, Qt.AlignCenter)
                    if viewport.intersects(prect):
                        self._hit_periods[p_key] = viewport.intersected(prect)
                    px += pw

                tot_str = f"{format_tokens(view['total_tokens'])} tok"
                _draw_text(p, QRectF(sx, srect.top() + 24.0, 130, 24), tot_str, pal["text"], 17, "Segoe UI", bold=True)
                tools_n = view.get("tools_count") or 0
                if tools_n:
                    tw = _advance(tot_str, 17, "Segoe UI", True)
                    _draw_text(p, QRectF(sx + tw + 6, srect.top() + 28, sw - seg_w - tw - 10, 18),
                               f"· {tools_n} tools", pal["muted"], 11, elide=True)

                # Monochromatic sage/mint segmented bar matching Hoversage
                seg_rect = QRectF(sx, srect.top() + 52.0, sw, 5.0)
                p.setPen(Qt.NoPen)
                p.setBrush(pal["track"])
                p.drawRoundedRect(seg_rect, 2.5, 2.5)
                contribs = view.get("contributors") or []
                tot_v = view["total_tokens"]
                if tot_v > 0 and contribs:
                    shades = (
                        pal["accent"],
                        QColor(pal["accent"].red(), pal["accent"].green(), pal["accent"].blue(), 175),
                        QColor(pal["secondary"].red(), pal["secondary"].green(), pal["secondary"].blue(), 180),
                        pal["muted"],
                    )
                    cur_x = seg_rect.left()
                    # Three named contributors plus the combined remainder.
                    amounts = [count for _, count in contribs[:3]]
                    if len(contribs) > 3:
                        amounts.append(tot_v - sum(amounts))
                    for idx, cval in enumerate(amounts):
                        seg_len = max(4.0, seg_rect.width() * (cval / tot_v))
                        if cur_x + seg_len > seg_rect.right():
                            seg_len = max(0.0, seg_rect.right() - cur_x)
                        visible = seg_len if idx == len(amounts) - 1 else seg_len - 2.0
                        if visible > 0:
                            p.setBrush(shades[idx])
                            p.drawRoundedRect(QRectF(cur_x, seg_rect.top(), visible, seg_rect.height()), 2.5, 2.5)
                        cur_x += seg_len

                if contribs and tot_v > 0:
                    parts = [f"{nm} {round(cv * 100 / tot_v)}%" for nm, cv in contribs[:3] if round(cv * 100 / tot_v) > 0]
                    btext = " · ".join(parts)
                else:
                    btext = "No activity in this period"
                _draw_text(p, QRectF(sx, srect.top() + 62.0, sw, 16), btext, pal["secondary"], 11, elide=True)

                # Bottom row: 7d sparkline on left + "7d trend" label right beside it
                self._draw_sparkline(p, QRectF(sx, srect.top() + 81.0, 56.0, 15.0),
                                     view.get("trend_7d") or [], pal["accent"], pal["muted"])
                _draw_text(p, QRectF(sx + 64.0, srect.top() + 80.0, 80, 16), "7d trend", pal["muted"], 11)
            cy += summary_h + card_gap

        # --- Provider Cards ---
        show_rem = view.get("show_remaining", True)
        if not providers:
            _draw_text(p, QRectF(x + 6, cy + 12, cw_card - 12, 40),
                       "Run Hoversage or click refresh to sync providers.", pal["muted"], 12)
        else:
            for prov in providers:
                ch = self._card_height(prov)
                crect = QRectF(x, cy, cw_card, ch)
                if crect.bottom() >= viewport.top() and crect.top() <= viewport.bottom():
                    is_alert = prov["status"] == "rate_limited" or any(b["used_percent"] >= 95.0 for b in prov["bars"])
                    is_hov = self._hovered == ("card", prov["key"])
                    self._draw_subcard(p, crect, pal, alert=is_alert, hovered=is_hov)

                    px0, pw = crect.left() + 14.0, crect.width() - 28.0
                    py = crect.top() + 10.0

                    hdr_rect = QRectF(crect.left(), crect.top(), crect.width(), 34.0)
                    if viewport.intersects(hdr_rect):
                        self._hit_cards.append((prov["key"], viewport.intersected(hdr_rect)))

                    # Crisp vector chevron (avoids U+2304 missing-glyph DirectWrite fallback opening 678 Windows fonts)
                    p.save()
                    p.setPen(QPen(pal["muted"], 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.setBrush(Qt.NoBrush)
                    cx, cy_c = px0 + 2.0, py + 10.0
                    if prov["collapsed"]:
                        p.drawLine(QPointF(cx - 1.8, cy_c - 3.2), QPointF(cx + 1.8, cy_c))
                        p.drawLine(QPointF(cx + 1.8, cy_c), QPointF(cx - 1.8, cy_c + 3.2))
                    else:
                        p.drawLine(QPointF(cx - 3.2, cy_c - 1.6), QPointF(cx, cy_c + 2.0))
                        p.drawLine(QPointF(cx, cy_c + 2.0), QPointF(cx + 3.2, cy_c - 1.6))
                    p.restore()

                    # Glow halo status dot
                    st = prov["status"]
                    dot_c = pal["accent"] if st == "connected" else pal["danger"] if st == "rate_limited" else pal["warn"] if st == "stale" else pal["muted"]
                    dot_center = QPointF(px0 + 16.0, py + 10.0)
                    halo = QColor(dot_c)
                    halo.setAlpha(48)
                    p.setPen(Qt.NoPen)
                    p.setBrush(halo)
                    p.drawEllipse(dot_center, 6.8, 6.8)
                    p.setBrush(dot_c)
                    p.drawEllipse(dot_center, 3.2, 3.2)

                    # Provider vector icon
                    _draw_provider_icon(p, prov["id"], px0 + 34.0, py + 10.0, pal["secondary"])

                    # Provider name + plan badge + optional right badge
                    name_x = px0 + 48.0
                    right_limit = crect.right() - 14.0
                    if prov["badge"]:
                        bw = min(pw * 0.36, _advance(prov["badge"], 10, "Segoe UI Semibold") + 12.0)
                        brect = QRectF(right_limit - bw, py + 2.0, bw, 17.0)
                        p.setPen(Qt.NoPen)
                        p.setBrush(pal["pill_bg"])
                        p.drawRoundedRect(brect, 5, 5)
                        _draw_text(p, brect.adjusted(4, 0, -4, 0), prov["badge"], pal["secondary"], 10,
                                   "Segoe UI Semibold", False, Qt.AlignCenter, elide=True)
                        right_limit = brect.left() - 6.0

                    name_w = max(50.0, right_limit - name_x)
                    plan_str = prov["plan"]
                    if plan_str:
                        plw = min(58.0, _advance(plan_str, 10, "Segoe UI Semibold") + 14.0)
                        nw = min(name_w - plw - 8.0, _advance(prov["name"], 14, "Segoe UI Semibold") + 4.0)
                        _draw_text(p, QRectF(name_x, py, nw, 20), prov["name"], pal["text"], 14, "Segoe UI Semibold", elide=True)
                        plrect = QRectF(name_x + nw + 8.0, py + 1.5, plw, 18.0)
                        p.setPen(Qt.NoPen)
                        p.setBrush(pal["pill_bg"])
                        p.drawRoundedRect(plrect, 5, 5)
                        _draw_text(p, plrect, plan_str, pal["secondary"], 10, "Segoe UI Semibold", False, Qt.AlignCenter, elide=True)
                    else:
                        _draw_text(p, QRectF(name_x, py, name_w, 20), prov["name"], pal["text"], 14, "Segoe UI Semibold", elide=True)

                    if not prov["collapsed"]:
                        by = py + 28.0
                        bars = prov["bars"]
                        if bars:
                            for b in bars:
                                used = b["used_percent"]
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

                                bc = pal["danger"] if used >= 95.0 else pal["warn"] if used >= 75.0 else pal["accent"]
                                val_c = pal["danger"] if used >= 95.0 else pal["text"]

                                val_w = min(pw * 0.70, _advance(right_txt, 12, "Consolas", True) + 3)
                                _draw_text(p, QRectF(px0, by, pw - val_w - 6, 16), str(b.get("label") or ""), pal["secondary"], 12, elide=True)
                                _draw_text(p, QRectF(px0 + pw - val_w, by, val_w, 16), right_txt, val_c,
                                           12, "Consolas", bold=True, align=Qt.AlignRight | Qt.AlignVCenter, elide=True)

                                # 7px luminous gradient bar with subtle 25%/50%/75% segment notches + pace tick
                                bar_rect = QRectF(px0, by + 20.0, pw, 7.0)
                                p.setPen(Qt.NoPen)
                                p.setBrush(pal["track"])
                                p.drawRoundedRect(bar_rect, 3.5, 3.5)
                                frac = shown / 100.0
                                if frac > 0:
                                    fw = max(7.0, bar_rect.width() * min(1.0, frac))
                                    fill_r = QRectF(bar_rect.left(), bar_rect.top(), fw, bar_rect.height())
                                    grad = QLinearGradient(fill_r.topLeft(), fill_r.topRight())
                                    grad.setColorAt(0.0, bc.darker(110))
                                    grad.setColorAt(0.75, bc)
                                    grad.setColorAt(1.0, bc.lighter(120))
                                    p.setBrush(grad)
                                    p.drawRoundedRect(fill_r, 3.5, 3.5)
                                    if fw > 12.0:
                                        p.setBrush(QColor(255, 255, 255, 55))
                                        p.drawRoundedRect(QRectF(fill_r.left() + 2.5, fill_r.top() + 0.7,
                                                                 fw - 5.0, 2.2), 1.1, 1.1)
                                    # Subtle segment divider ticks at 25/50/75%
                                    p.setPen(QPen(QColor(0, 0, 0, 55 if pal["dark"] else 35), 1.0))
                                    for q in (0.25, 0.5, 0.75):
                                        qx = bar_rect.left() + bar_rect.width() * q
                                        if qx < bar_rect.left() + fw - 2.0:
                                            p.drawLine(QPointF(qx, bar_rect.top()), QPointF(qx, bar_rect.bottom()))

                                pace = pace_position(b, now_utc, show_rem)
                                if pace is not None:
                                    tx = bar_rect.left() + bar_rect.width() * pace
                                    p.setPen(QPen(pal["secondary"], 1.5))
                                    p.drawLine(QPointF(tx, bar_rect.top() - 3.0), QPointF(tx, bar_rect.bottom() + 3.0))
                                    p.setPen(Qt.NoPen)
                                    p.setBrush(pal["text"])
                                    p.drawEllipse(QPointF(tx, bar_rect.top() - 3.0), 1.5, 1.5)
                                by += 35.0
                        elif prov["note"]:
                            _draw_text(p, QRectF(px0, by, pw, 18), prov["note"], pal["muted"], 11, elide=True)
                            by += 22.0

                        lt = prov.get("local_tokens")
                        if lt and (lt.get("today_tokens") or lt.get("week_tokens") or lt.get("month_tokens")):
                            tok_line = (
                                f"Today {format_tokens(lt.get('today_tokens'))} tok · "
                                f"7d {format_tokens(lt.get('week_tokens'))} · "
                                f"30d {format_tokens(lt.get('month_tokens'))}"
                            )
                            _draw_text(p, QRectF(px0, by + 2.0, pw - 52.0, 16), tok_line, pal["muted"], 11, elide=True)
                            self._draw_sparkline(p, QRectF(crect.right() - 14.0 - 44.0, by + 3.0, 44.0, 13.0),
                                                 prov.get("spark") or [], pal["accent"], pal["muted"])
                cy += ch + card_gap

        # Soft scroll-edge dissolve when content overflows viewport
        fade_h = 18.0
        if self._max_scroll > 0.5:
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            if self._scroll > 1.0:
                fg_top = QLinearGradient(0, viewport.top(), 0, viewport.top() + fade_h)
                fg_top.setColorAt(0.0, QColor(0, 0, 0, 235))
                fg_top.setColorAt(1.0, QColor(0, 0, 0, 0))
                p.fillRect(QRectF(viewport.left() - 1, viewport.top(), viewport.width() + 2, fade_h), fg_top)
            if self._scroll < self._max_scroll - 1.0:
                fg_bot = QLinearGradient(0, viewport.bottom() - fade_h, 0, viewport.bottom())
                fg_bot.setColorAt(0.0, QColor(0, 0, 0, 0))
                fg_bot.setColorAt(1.0, QColor(0, 0, 0, 235))
                p.fillRect(QRectF(viewport.left() - 1, viewport.bottom() - fade_h, viewport.width() + 2, fade_h), fg_bot)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        p.restore()

        # --- Scrollbar ---
        if self._max_scroll > 0:
            sb_h = max(28.0, viewport.height() * (viewport.height() / max(1.0, total_h)))
            sb_y = viewport.top() + (viewport.height() - sb_h) * (self._scroll / self._max_scroll)
            p.setPen(Qt.NoPen)
            p.setBrush(pal["scrollbar"])
            p.drawRoundedRect(QRectF(r.right() - 11.0, sb_y, 3.5, sb_h), 1.75, 1.75)

        # --- Footer Divider + Footer ---
        fy = r.bottom() - ftr_h
        p.setPen(QPen(pal["divider"], 1.0))
        p.drawLine(QPointF(x, fy), QPointF(x + w, fy))

        self._last_ago = format_synced_ago(view.get('updated_at'), now_utc)
        sync_left = "Syncing…" if self._refreshing else (
            f"Synced {self._last_ago} · {format_tokens(view['total_tokens'])} tok"
        )
        _draw_text(p, QRectF(x, fy, w - 174.0, ftr_h), sync_left, pal["secondary"], 11, elide=True)

        # Footer buttons: Sort | Full | % Left
        btn_y = fy + (ftr_h - 24.0) / 2.0
        mode_rect = QRectF(x + w - 58.0, btn_y, 58.0, 24.0)
        cmp_rect = QRectF(mode_rect.left() - 6.0 - 50.0, btn_y, 50.0, 24.0)
        sort_rect = QRectF(cmp_rect.left() - 6.0 - 48.0, btn_y, 48.0, 24.0)
        self._hit_mode = mode_rect
        self._hit_compact = cmp_rect
        self._hit_sort = sort_rect

        sort_lbl = {"default": "Sort", "usage": "Hot", "name": "A-Z"}.get(view.get("sort_order") or "default", "Sort")
        self._draw_footer_btn(p, sort_rect, sort_lbl, (view.get("sort_order") or "default") != "default", pal,
                              hovered=self._hovered == "sort")
        is_cmp = bool(self.cfg.get("compact", False))
        self._draw_footer_btn(p, cmp_rect, "Slim" if is_cmp else "Full", is_cmp, pal,
                              hovered=self._hovered == "compact")
        self._draw_footer_btn(p, mode_rect, "% Left" if show_rem else "% Used", False, pal,
                              hovered=self._hovered == "mode")
