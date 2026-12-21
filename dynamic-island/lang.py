"""Shared translations. The island can override the widgets' language."""
import json
import os

ROOT = os.path.dirname(os.path.abspath(__file__))


def find_widgets_dir():
    """Папка виджетов рядом с островом: «виджеты» или desktop-widgets (как в репозитории)."""
    parent = os.path.dirname(ROOT)
    for name in ("виджеты", "desktop-widgets", "widgets"):
        if os.path.isfile(os.path.join(parent, name, "main.py")):
            return os.path.join(parent, name)
    return os.path.join(parent, "desktop-widgets")


LANGS = (("ru", "Русский"), ("en", "English"), ("uk", "Українська"), ("es", "Español"))


def _load(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def system_lang():
    """Язык по умолчанию (в настройках ещё не выбран) — как у Windows: русский для России и соседей, иначе английский."""
    try:
        import ctypes
        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
    except Exception:
        return "ru"
    if primary == 0x22:  # украинский
        return "uk"
    if primary == 0x0A:  # испанский
        return "es"
    # ru, be, kk, ky, uz, tg
    return "ru" if primary in (0x19, 0x23, 0x3F, 0x40, 0x43, 0x28) else "en"


def choose_language(*codes):
    for code in codes:
        if isinstance(code, str) and code in dict(LANGS):
            return code
    return system_lang()


def _read_lang():
    own = _load(os.path.join(ROOT, "config.json"))
    override = None
    if os.path.isfile(os.path.join(ROOT, "island.py")):
        override = own.get("lang")
        folder = own.get("widgets_dir")
        if not isinstance(folder, str) or not folder:
            folder = find_widgets_dir()
        own = _load(os.path.join(folder, "config.json"))
    app = own.get("app")
    return choose_language(override, app.get("lang") if isinstance(app, dict) else None)


LANG = _read_lang()
EN = _load(os.path.join(ROOT, f"lang_{LANG}.json")) if LANG != "ru" and LANG in dict(LANGS) else {}


def tr(text):
    return EN.get(text, text) if EN else text
