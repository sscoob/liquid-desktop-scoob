"""Lazy widget registry: imports only enabled widgets on --tray boot; loads all on demand."""
import importlib

# каталог: новый виджет — добавить сюда (и значок в icons.TILES)
REGISTRY = (
    ("player", "player", "PlayerWidget"),
    ("lyrics", "lyrics", "LyricsWidget"),
    ("visualizer", "visualizer", "VisualizerWidget"),
    ("meteoclock", "meteoclock", "MeteoClockWidget"),
    ("analog", "analog", "AnalogClockWidget"),
    ("clock", "clock", "ClockWidget"),
    ("worldclock", "worldclock", "WorldClockWidget"),
    ("weather", "weather", "WeatherWidget"),
    ("air", "air", "AirWidget"),
    ("sun", "sun", "SunWidget"),
    ("calendar", "calendar_month", "CalendarWidget"),
    ("progress", "progress", "ProgressWidget"),
    ("countdown", "countdown", "CountdownWidget"),
    ("timer", "timer", "TimerWidget"),
    ("stopwatch", "stopwatch", "StopwatchWidget"),
    ("water", "water", "WaterWidget"),
    ("habits", "habits", "HabitsWidget"),
    ("todo", "todo", "TodoWidget"),
    ("notes", "notes", "NotesWidget"),
    ("clipboard", "clipboard", "ClipboardWidget"),
    ("calc", "calc", "CalcWidget"),
    ("claude", "claude", "ClaudeWidget"),
    ("hoversage", "hoversage", "HoversageWidget"),
    ("system", "system", "SystemWidget"),
    ("processes", "processes", "ProcessesWidget"),
    ("network", "network", "NetworkWidget"),
    ("gpu", "gpu", "GpuWidget"),
    ("battery", "battery", "BatteryWidget"),
    ("ping", "ping", "PingWidget"),
    ("volume", "volume", "VolumeWidget"),
    ("currency", "currency", "CurrencyWidget"),
    ("photo", "photo", "PhotoWidget"),
    ("gif", "gif", "GifWidget"),
    ("folder", "folder", "FolderWidget"),
    ("focus", "focus", "FocusWidget"),
    ("breathe", "breathe", "BreatheWidget"),
    ("dice", "dice", "DiceWidget"),
    ("moon", "moon", "MoonWidget"),
    ("quick", "quick", "QuickWidget"),
    ("tools", "tools", "ToolsWidget"),
)

COPYABLE_KEYS = ("photo", "gif", "folder")
BY_KEY = {key: (mod, cls) for key, mod, cls in REGISTRY}
BY_CLASS = {cls: (mod, key) for key, mod, cls in REGISTRY}
MOD_NAMES = {mod for _, mod, _ in REGISTRY}

_loaded = {}
_extra = []
_all = None
_copyable = None
_copies = {}


def get_class(key):
    """Import and return a single widget class by key without importing the rest."""
    cls = _loaded.get(key)
    if cls is not None:
        return cls
    spec = BY_KEY.get(key)
    if spec is not None:
        mod_name, cls_name = spec
        mod = importlib.import_module(f"widgets.{mod_name}")
        cls = getattr(mod, cls_name)
        _loaded[key] = cls
        globals()[cls_name] = cls
        return cls
    for extra in _extra:
        if extra.key == key:
            return extra
    return None


def register_extra(cls):
    """Register a loaded mod widget without forcing all built-in widgets to import."""
    if not any(c.key == cls.key for c in _extra):
        _extra.append(cls)
    if _all is not None and not any(c.key == cls.key for c in _all):
        _all.append(cls)


def unregister_extra(key):
    """Remove a mod widget by key."""
    _extra[:] = [c for c in _extra if c.key != key]
    if _all is not None:
        _all[:] = [c for c in _all if c.key != key]


def load_all():
    """Import every registered widget class (used when Settings Hub / Gallery opens)."""
    global _all
    if _all is None:
        items = [get_class(key) for key, _, _ in REGISTRY]
        seen = {c.key for c in items}
        for c in _extra:
            if c.key not in seen:
                items.append(c)
                seen.add(c.key)
        _all = items
        globals()["ALL"] = _all
    return _all


def copy_class(base_key, n):
    key = f"{base_key}_{n}"
    if key not in _copies:
        base = get_class(base_key)
        _copies[key] = type(f"{base.__name__}{n}", (base,), {"key": key, "title": f"{base.title} {n}", "copy_of": base_key})
    return _copies[key]


def __getattr__(name):
    global _copyable
    if name == "ALL":
        return load_all()
    if name == "COPYABLE":
        if _copyable is None:
            _copyable = {k: get_class(k) for k in COPYABLE_KEYS}
            globals()["COPYABLE"] = _copyable
        return _copyable
    if name in BY_CLASS:
        _, key = BY_CLASS[name]
        return get_class(key)
    if name in MOD_NAMES:
        mod = importlib.import_module(f"widgets.{name}")
        globals()[name] = mod
        return mod
    raise AttributeError(f"module 'widgets' has no attribute {name!r}")
