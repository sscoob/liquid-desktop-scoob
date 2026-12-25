"""Связь с виджетами (папка виджетов рядом) и своё: настройки острова, громкость.

Таймер и «Фокус» — те же, что у виджетов: их состояние лежит в config.json виджетов, остров его читает.
Менять (пауза, +1 мин, сброс) — через сами виджеты, если они запущены (команда «cfg» в их окно-сервер):
иначе они перезаписали бы файл своей копией. Не запущены — правим файл сами.
Claude — claude_status.json виджетов (его пишет хук Claude Code)."""
import applog
import ipc
import json
import os
import shutil
import subprocess
import time

from lang import find_widgets_dir

ROOT = os.path.dirname(os.path.abspath(__file__))
SERVER = "LiquidDesktopScoob-Widgets"  # окно-сервер виджетов (main.py виджетов)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HOVERSAGE_REPO_EXE = r"C:\Documents\Github Repos\My Projects\hoversage\target\release\hoversage.exe"
_HS_PROVIDER_ORDER = (
    "claude", "codex", "antigravity", "copilot", "gemini_cli", "kiro", "cline",
    "mistral_vibe", "opencode", "kilo", "cursor", "openrouter", "deepseek",
    "roo_code", "moonshot", "siliconflow", "zai", "synthetic", "novita",
    "venice", "nanogpt", "chutes", "minimax", "requesty", "hyperbolic",
)
_HS_RANK = {pid: i for i, pid in enumerate(_HS_PROVIDER_ORDER)}
_HS_ACCENTS = {
    "sage": "#10e88a", "cyan": "#22d3ee", "cobalt": "#60a5fa",
    "amber": "#f59e0b", "coral": "#fb7185", "mono": "#e4e4ea",
}


def _fmt_tokens(count):
    try:
        n = max(0, int(count or 0))
    except (TypeError, ValueError, OverflowError):
        return "0"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _fmt_reset(resets_at):
    if not isinstance(resets_at, str) or not resets_at.strip():
        return ""
    from datetime import datetime, timezone
    txt = resets_at.strip()
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        secs = int((dt.astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, OverflowError):
        return ""
    if secs <= 0:
        return "now"
    if secs < 3600:
        return f"{max(1, secs // 60)}m"
    if secs < 86400:
        return f"{secs // 3600}h {(secs % 3600) // 60}m"
    return f"{secs // 86400}d {(secs % 86400) // 3600}h"


def find_hoversage_exe():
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


def open_hoversage():
    exe = find_hoversage_exe()
    if not exe:
        return False
    try:
        subprocess.Popen([exe, "--open"], creationflags=NO_WINDOW)
        return True
    except OSError as err:
        applog.error("bridge.open_hoversage", err)
        return False



def replace_retry(tmp, path):
    """os.replace, но файл в этот миг может читать другая программа (виджеты ↔ остров) — Windows не даёт
    его заменить, и раньше это роняло программу. Ждём и пробуем ещё; не вышло — правка не сохранится, но и не упадём."""
    import time as _t
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:
            _t.sleep(0.03 * (attempt + 1))
    return False

class Settings:
    """Свой config.json острова."""

    def __init__(self):
        self.path = os.path.join(ROOT, "config.json")
        try:
            with open(self.path, encoding="utf-8-sig") as f:  # -sig: Блокнот мог дописать BOM
                self.data = json.load(f)
            if not isinstance(self.data, dict):
                raise ValueError("не словарь")
        except FileNotFoundError:
            self.data = {}
        except (OSError, ValueError):  # испорчен — отложить копию, а не затереть молча
            self.data = {}
            try:
                os.replace(self.path, self.path[:-5] + time.strftime(".broken-%Y%m%d-%H%M%S.json"))
            except OSError:
                pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.reload_if_changed()  # раздел «Остров» в окне виджетов мог только что поменять файл — не затереть
        self.data[key] = value
        tmp = self.path + ".island.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        replace_retry(tmp, self.path)
        self.mtime = self._mtime()

    def _mtime(self):
        try:
            return os.path.getmtime(self.path)
        except OSError:
            return None

    def reload_if_changed(self):
        """Файл поменяли снаружи (раздел «Остров» в окне виджетов) — перечитать. -> поменялся ли."""
        m = self._mtime()
        if m is None or m == getattr(self, "mtime", None):
            return False
        try:
            with open(self.path, encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return False  # как раз пишут — в следующий раз
        if not isinstance(data, dict):
            return False
        self.data, self.mtime = data, m
        return True


settings = Settings()


class Widgets:
    def __init__(self):
        folder = settings.get("widgets_dir")
        self.dir = folder if isinstance(folder, str) and folder else find_widgets_dir()
        self.config_path = os.path.join(self.dir, "config.json")
        self.status_path = os.path.join(self.dir, "claude_status.json")
        self.cfg, self.cfg_mtime = {}, 0
        self.alive, self.alive_checked = False, 0.0
        self.claude, self.claude_mtime = {}, 0
        self.alert_path = os.path.join(self.dir, "weather_alert.json")
        self.alert_mtime, self.alert_checked = 0, 0.0

    def section(self, name):
        """Раздел настроек виджетов (перечитываем, когда файл поменялся)."""
        # зовут по нескольку раз за такт (4 раза в секунду) — дату файла смотрим не чаще раза в 0.5 с
        now = time.monotonic()
        if now - getattr(self, "_cfg_seen", -1.0) < 0.5:
            return self.cfg.setdefault(name, {})
        self._cfg_seen = now
        try:
            m = os.path.getmtime(self.config_path)
        except OSError:
            return self.cfg.setdefault(name, {})
        if m != self.cfg_mtime:
            try:
                with open(self.config_path, encoding="utf-8-sig") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    ipc.clean_counters(data)
                    self.cfg = {k: v for k, v in data.items() if isinstance(v, dict)}
                    self.cfg_mtime = m
            except (OSError, ValueError):
                pass  # виджеты как раз пишут — прочитаем в следующий раз
        return self.cfg.setdefault(name, {})

    def running(self):
        now = time.monotonic()
        if now - self.alive_checked > 3:
            self.alive_checked = now
            # раньше — подключение с waitForConnected/waitForBytesWritten в главном потоке: виджеты закрылись
            # в этот миг — остров висел намертво, а с ним и перехват клавиш (ввод тормозил во всей системе)
            self.alive = ipc.alive(SERVER)
        return self.alive

    def widget_open(self, key):
        """Виджет стоит на столе (тогда он сам пищит и переключает) — по настройкам виджетов."""
        return self.running() and bool(self.section(key).get("visible"))

    def patch(self, name, changes):
        """Поменять раздел: {ключ: значение}, None — убрать ключ."""
        # Recheck at write time. A cached result can outlive a restart of the other app.
        self.alive, self.alive_checked = ipc.alive(SERVER), time.monotonic()
        if self.alive:
            part = self.section(name)
        else:
            try:
                with open(self.config_path, encoding="utf-8-sig") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return
            if not isinstance(data, dict) or not isinstance(data.get(name, {}), dict):
                return
            part = data.setdefault(name, {})
        for k, v in changes.items():
            if v is None:
                part.pop(k, None)
            else:
                part[k] = v
        if self.alive:
            ipc.send(SERVER, "cfg " + json.dumps({"section": name, "set": changes}, ensure_ascii=False))
            return
        tmp = self.config_path + ".island.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            if not replace_retry(tmp, self.config_path):
                return
            self.cfg_mtime = os.path.getmtime(self.config_path)
        except OSError:
            return
        ipc.clean_counters(data)
        self.cfg = {k: v for k, v in data.items() if isinstance(v, dict)}

    def claude_status(self):
        try:
            m = os.path.getmtime(self.status_path)
        except OSError:
            return self.claude
        if m != self.claude_mtime:
            try:
                with open(self.status_path, encoding="utf-8-sig") as f:
                    self.claude = json.load(f)
                self.claude_mtime = m
            except (OSError, ValueError):
                pass
        return self.claude

    def weather_now(self):
        """Сводка погоды от виджета «Погода» (weather_now.json) или None, если её нет или ей больше 2 часов."""
        now = time.monotonic()
        if now - getattr(self, "now_checked", -1e9) > 20:
            self.now_checked = now
            path = os.path.join(self.dir, "weather_now.json")
            try:
                m = os.path.getmtime(path)
                if m != getattr(self, "now_mtime", None):
                    with open(path, encoding="utf-8-sig") as f:
                        self.now_data = json.load(f)
                    self.now_mtime = m
            except (OSError, ValueError):
                self.now_data = self.now_mtime = None
        snap = getattr(self, "now_data", None)
        if (not isinstance(snap, dict) or type(snap.get("temp")) is not int
                or type(snap.get("updated")) not in (float, int) or not snap["updated"] >= time.time() - 7200):
            return None
        return snap

    def weather_alert(self):
        """Новое предупреждение «Погоды» (через N мин дождь / дождь закончится) — один раз, иначе None.
        Файл пишет виджет «Погода» после каждого обновления; проверяем раз в 30 с."""
        now = time.monotonic()
        if now - self.alert_checked < 30:
            return None
        self.alert_checked = now
        try:
            m = os.path.getmtime(self.alert_path)
            if m == self.alert_mtime:
                return None
            with open(self.alert_path, encoding="utf-8-sig") as f:
                alert = json.load(f)
            self.alert_mtime = m
        except (OSError, ValueError):
            return None
        if (not isinstance(alert, dict) or not alert.get("key") or type(alert.get("updated")) not in (int, float)
                or not alert["updated"] >= time.time() - 20 * 60):
            return None  # пусто или старое (прогноз мог уже сбыться)
        return alert

    def _load_hoversage(self):
        """Cached reader for %APPDATA%\\Hoversage (last_good.json, config.json, daily_tokens.json)."""
        now = time.monotonic()
        if now - getattr(self, "_hs_checked", -1e9) > 3.0:
            self._hs_checked = now
            base = None
            for env in ("APPDATA", "LOCALAPPDATA"):
                d = os.environ.get(env)
                if d and os.path.isfile(os.path.join(d, "Hoversage", "last_good.json")):
                    base = os.path.join(d, "Hoversage")
                    break
            if not base:
                self._hs_cache = None
                self._hs_sig = None
            else:
                path = os.path.join(base, "last_good.json")
                cfg_path = os.path.join(base, "config.json")
                daily_path = os.path.join(base, "daily_tokens.json")
                try:
                    sig = (
                        os.path.getmtime(path),
                        os.path.getmtime(cfg_path) if os.path.isfile(cfg_path) else 0,
                        os.path.getmtime(daily_path) if os.path.isfile(daily_path) else 0,
                    )
                    if sig != getattr(self, "_hs_sig", None):
                        with open(path, encoding="utf-8-sig") as f:
                            raw = json.load(f)
                        cfg = {}
                        if os.path.isfile(cfg_path):
                            try:
                                with open(cfg_path, encoding="utf-8-sig") as f:
                                    c = json.load(f)
                                if isinstance(c, dict):
                                    cfg = c
                            except (OSError, ValueError):
                                pass
                        daily = {}
                        if os.path.isfile(daily_path):
                            try:
                                with open(daily_path, encoding="utf-8-sig") as f:
                                    d_json = json.load(f)
                                if isinstance(d_json, dict):
                                    daily = d_json
                            except (OSError, ValueError):
                                pass
                        self._hs_sig = sig
                        self._hs_cache = (raw, cfg, daily)
                except ValueError:
                    self._hs_sig = None
                    self._hs_cache = None
                except OSError:
                    pass
        return getattr(self, "_hs_cache", None)

    @staticmethod
    def _hs_snaps(raw):
        if isinstance(raw, dict):
            if isinstance(raw.get("providers"), list):
                return [p for p in raw["providers"] if isinstance(p, dict)]
            return [v for v in raw.values() if isinstance(v, dict) and v.get("id")]
        if isinstance(raw, list):
            return [p for p in raw if isinstance(p, dict)]
        return []

    def hoversage_quota(self, agent):
        """Cached primary quota bar for an AI agent from %APPDATA%\\Hoversage\\last_good.json.
        Returns dict(label, shown, used, reset, remaining, name) or None."""
        if not agent:
            return None
        cached = self._load_hoversage()
        if not cached:
            return None
        raw, cfg, _ = cached
        snaps = self._hs_snaps(raw)
        want = str(agent).lower()

        def _match_id(s):
            pid = str(s.get("id") or "").lower()
            return pid == want or pid.startswith(want + "_") or pid.startswith(want + ":")

        matches = [s for s in snaps if _match_id(s)
                   and str(s.get("status") or "").lower() in ("connected", "rate_limited")]
        if not matches:
            return None
        matches.sort(key=lambda s: (0 if not s.get("account_id") else 1, str(s.get("name") or "")))
        snap = next((s for s in matches if isinstance(s.get("bars"), list) and s["bars"]), matches[0])
        bars = [b for b in (snap.get("bars") or []) if isinstance(b, dict)]
        if not bars:
            return None
        bar = bars[0]
        try:
            used = float(bar.get("used_percent") or 0.0)
        except (TypeError, ValueError):
            return None
        if used != used:
            return None
        show_rem = str(cfg.get("percent_display") or "remaining").lower() != "used"
        shown = max(0.0, min(100.0, 100.0 - used)) if show_rem else max(0.0, min(100.0, used))
        return {
            "label": str(bar.get("label") or ""),
            "shown": shown,
            "used": max(0.0, min(100.0, used)),
            "reset": _fmt_reset(bar.get("resets_at")),
            "remaining": show_rem,
            "name": str(snap.get("name") or agent),
        }

    def hoversage_summary(self):
        """Live Hoversage overview for Dynamic Island drop, expanded card, and quota alerts."""
        cached = self._load_hoversage()
        if not cached:
            return None
        raw, cfg, daily = cached
        snaps = self._hs_snaps(raw)
        hidden = {str(k).lower() for k in (cfg.get("hidden_providers") or []) if isinstance(k, str)}
        hidden_accts = {str(k).lower() for k in (cfg.get("hidden_accounts") or []) if isinstance(k, str)}
        nicks = cfg.get("account_nicknames") if isinstance(cfg.get("account_nicknames"), dict) else {}
        show_rem = str(cfg.get("percent_display") or "remaining").lower() != "used"
        accent = _HS_ACCENTS.get(str(cfg.get("accent") or "sage").lower(), "#10e88a")

        live = []
        today_tokens = 0
        alerts = []
        min_rem = 100.0
        max_used = 0.0

        for s in snaps:
            pid = str(s.get("id") or "").strip()
            aid = str(s.get("account_id") or "").strip()
            key = f"{pid}:{aid}" if aid else pid
            if not pid or pid.lower() in hidden or key.lower() in hidden_accts:
                continue
            status = str(s.get("status") or "").lower()
            if status not in ("connected", "rate_limited"):
                continue
            lt = s.get("local_tokens")
            if isinstance(lt, dict):
                try:
                    today_tokens += max(0, int(lt.get("today_tokens") or 0))
                except (TypeError, ValueError, OverflowError):
                    pass
            bars = [b for b in (s.get("bars") or []) if isinstance(b, dict)]
            bar_entry = None
            for b in bars:
                try:
                    u = float(b.get("used_percent") or 0.0)
                except (TypeError, ValueError):
                    continue
                if u != u:
                    continue
                u = max(0.0, min(100.0, u))
                if bar_entry is None or u > bar_entry["used"]:
                    bar_entry = {
                        "label": str(b.get("label") or ""),
                        "used": u,
                        "shown": (100.0 - u) if show_rem else u,
                        "reset": _fmt_reset(b.get("resets_at")),
                        "resets_at": str(b.get("resets_at") or ""),
                    }
            name = str(nicks.get(key) or s.get("name") or s.get("account_label") or pid).strip()
            entry = {
                "key": key,
                "id": pid,
                "name": name,
                "status": status,
                "label": bar_entry["label"] if bar_entry else "",
                "used": bar_entry["used"] if bar_entry else 0.0,
                "shown": bar_entry["shown"] if bar_entry else (100.0 if show_rem else 0.0),
                "reset": bar_entry["reset"] if bar_entry else "",
                "remaining": show_rem,
                "has_bar": bar_entry is not None,
            }
            live.append(entry)
            if bar_entry is not None:
                min_rem = min(min_rem, 100.0 - bar_entry["used"])
                max_used = max(max_used, bar_entry["used"])
                if status == "rate_limited" or bar_entry["used"] >= 90.0:
                    alerts.append({
                        "fp": f"{key}|{bar_entry['label']}|{bar_entry['resets_at']}|{'lim' if status == 'rate_limited' or bar_entry['used'] >= 95.0 else 'low'}",
                        "key": key,
                        "name": name,
                        "label": bar_entry["label"],
                        "used": bar_entry["used"],
                        "shown": bar_entry["shown"],
                        "reset": bar_entry["reset"],
                        "remaining": show_rem,
                        "status": status,
                    })

        if not live:
            return None
        if today_tokens == 0 and isinstance(daily.get("days"), dict):
            today_key = time.strftime("%Y-%m-%d")
            try:
                today_tokens = max(0, int(daily["days"].get(today_key) or 0))
            except (TypeError, ValueError, OverflowError):
                today_tokens = 0

        # Prioritize active/hot quota bars first, then canonical Hoversage order.
        with_bars = [p for p in live if p["has_bar"]]
        with_bars.sort(key=lambda p: (
            0 if p["status"] == "rate_limited" else 1,
            -round(p["used"], 1) if p["used"] > 0.5 else 0.0,
            _HS_RANK.get(p["id"].lower(), 999),
            p["name"].lower(),
        ))
        return {
            "live_count": len(live),
            "today_tokens": today_tokens,
            "today_text": _fmt_tokens(today_tokens),
            "accent": accent,
            "remaining": show_rem,
            "min_remaining": min_rem,
            "max_used": max_used,
            "providers": with_bars[:3],
            "alerts": alerts,
        }


widgets = Widgets()


# ---------- таймер и помидор: те же поля, что у виджетов «Таймер» и «Фокус» ----------

FOCUS_PRESETS = {"25/5": (25, 5), "50/10": (50, 10)}


def timer_cfg():
    c = widgets.section("timer")
    c.setdefault("duration", 5 * 60)
    return c


def timer_left(c, now):
    if c.get("end"):
        return max(0.0, c["end"] - now)
    return float(c.get("left", c["duration"]))


def focus_cfg():
    c = widgets.section("focus")
    c.setdefault("preset", "25/5")
    c.setdefault("mode", "work")
    return c


def focus_length(c, mode=None):
    work, rest = FOCUS_PRESETS.get(c["preset"], (25, 5))
    return (work if (mode or c["mode"]) == "work" else rest) * 60


def focus_left(c, now):
    if c.get("end"):
        return max(0.0, c["end"] - now)
    return float(c.get("left", focus_length(c)))


def focus_today(c):
    d = c.get("done", {})
    return d.get("count", 0) if d.get("day") == time.strftime("%Y-%m-%d") else 0


# ---------- громкость ----------

class Audio:
    """Общая громкость (Windows Core Audio через pycaw): прочитать, поменять, какое устройство."""

    def __init__(self):
        self.endpoint, self.name = None, ""
        self.refresh()

    def refresh(self):
        try:
            from pycaw.pycaw import AudioUtilities
            # раз в 5 с: то же ли устройство. GetSpeakers читает все свойства устройства (десятки вызовов COM,
            # ~0.5% ядра у острова) — сначала только номер устройства по умолчанию, свойства — если сменилось
            import comtypes
            from pycaw.utils import CLSID_MMDeviceEnumerator, EDataFlow, ERole, IMMDeviceEnumerator
            if getattr(self, "_enum", None) is None:
                self._enum = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator,
                                                       comtypes.CLSCTX_INPROC_SERVER)
            raw = self._enum.GetDefaultAudioEndpoint(EDataFlow.eRender.value, ERole.eMultimedia.value)
            dev_id = raw.GetId()
            if self.endpoint is not None and dev_id == getattr(self, "_dev_id", None):
                return
            dev = AudioUtilities.CreateDevice(raw)
            self._dev_id = dev_id
            self.endpoint = dev.EndpointVolume
            name = dev.FriendlyName or ""
            # «Динамики (fifine Headset)» -> «fifine Headset»
            self.name = name[name.find("(") + 1:name.rfind(")")] if "(" in name and name.endswith(")") else name
        except Exception as _err:
            applog.error("bridge.Audio.refresh", _err)
            self.endpoint = None
            self._enum = None

    def read(self):
        """(громкость 0..1, без звука?) или None."""
        if self.endpoint is None:  # нет устройства вывода (наушники вынули)
            return None
        try:
            return round(self.endpoint.GetMasterVolumeLevelScalar(), 3), bool(self.endpoint.GetMute())
        except Exception as _err:
            applog.error("bridge.Audio.read", _err)
            return None

    def set(self, v):
        """Громкость 0..1 (тянут ползунок); выше нуля — снять «без звука»."""
        try:
            v = max(0.0, min(1.0, v))
            self.endpoint.SetMasterVolumeLevelScalar(v, None)
            if v > 0 and self.endpoint.GetMute():
                self.endpoint.SetMute(0, None)
        except Exception as _err:
            applog.error("bridge.Audio.set", _err)

    def change(self, delta):
        try:
            v = max(0.0, min(1.0, self.endpoint.GetMasterVolumeLevelScalar() + delta))
            self.endpoint.SetMasterVolumeLevelScalar(v, None)
            if v > 0 and self.endpoint.GetMute():
                self.endpoint.SetMute(0, None)
        except Exception as _err:
            applog.error("bridge.Audio.change", _err)

