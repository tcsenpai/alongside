"""Agent strings come from the same JSON files as the web app (shared/locales)."""
import json
import locale
import os
from pathlib import Path

_DIRS = [Path(__file__).parent / "locales", Path(__file__).resolve().parents[2] / "shared" / "locales"]   # bundled, then repo checkout


def lang() -> str:
    raw = os.environ.get("CC_LANG") or (locale.getlocale()[0] or os.environ.get("LANG", "en")) or "en"
    code = raw.replace("-", "_").split("_")[0].lower()
    return code if code in ("en", "it", "es") else "en"


def load(code: str | None = None) -> dict:
    code = code or lang()
    for d in _DIRS:
        f = d / f"{code}.json"
        if f.is_file():
            return json.loads(f.read_text())["agent"]
    raise FileNotFoundError(f"locale {code} not found")


def t(strings: dict, key: str, **vars: str) -> str:
    out = strings[key]
    for k, v in vars.items():
        out = out.replace("{{" + k + "}}", v)
    return out
