"""Local studio settings. API keys stay on this computer and are never sent back."""
import json
import os
import shutil
import threading

from video_forge import studio_store as store

KEYS = ("openrouter", "gemini", "groq")
# Checked on 22 Dec 2026 in the providers' own model lists. All of them can be changed in Settings.
DEFAULTS = {
    "ollama_model": "",
    "vision_model": "",
    "openrouter_key": "",
    "gemini_key": "",
    "groq_key": "",
    "openrouter_model": "openrouter/free",
    "gemini_model": "gemini-3.8-flash",
    "groq_model": "openai/gpt-oss-120b",
    "auto_resume": False,
    "research_contact": "",
}
# These were our defaults once and are saved in older settings files. The providers have switched them off.
RETIRED = {"gemini_model": {"gemini-2.0-flash"}, "groq_model": {"llama-3.3-70b-versatile"}}
lock = threading.RLock()


def path():
    return store.ROOT / "settings.json"


def load():
    try:
        data = json.loads(path().read_text(encoding="utf8"))
    except (OSError, ValueError):
        return dict(DEFAULTS)
    if not isinstance(data, dict):
        return dict(DEFAULTS)
    kept = {k: data[k] for k, v in DEFAULTS.items() if k in data and type(data[k]) is type(v)}
    return {**DEFAULTS, **{k: v for k, v in kept.items() if v not in RETIRED.get(k, ())}}


def readable():
    try:
        return isinstance(json.loads(path().read_text(encoding="utf8")), dict)
    except (OSError, ValueError):
        return False


def save(update, clear=False):
    """Merge changes into the file. An empty key only removes the saved one together with clear=True."""
    with lock:
        data = load()
        for name, value in update.items():
            if name not in DEFAULTS or type(value) is not type(DEFAULTS[name]):
                raise ValueError("Unknown setting")
            if isinstance(value, str):
                value = value.strip()
            if name.endswith("_key") and not value and not clear:
                continue
            data[name] = value
        file = path()
        file.parent.mkdir(parents=True, exist_ok=True)
        if file.is_file() and not readable():
            # A damaged file may still hold keys that somebody can copy out by hand.
            shutil.copyfile(file, file.with_suffix(".damaged.json"))
        # A crash in the middle of writing must not cost the user the saved keys.
        fresh = file.with_name(f"settings.{store.uid()}.tmp")
        try:
            fresh.write_text(json.dumps(data, indent=2), encoding="utf8")
            os.replace(fresh, file)
        finally:
            fresh.unlink(missing_ok=True)
    return public()


def key(name):
    env = os.environ.get(f"VF_{name.upper()}_API_KEY") or os.environ.get(f"{name.upper()}_API_KEY")
    return env or load().get(f"{name}_key", "")


def public():
    data = load()
    return {
        **{k: v for k, v in data.items() if not k.endswith("_key")},
        **{f"has_{name}": bool(key(name)) for name in KEYS},
    }
