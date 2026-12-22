"""Local studio settings. API keys stay on this computer and are never sent back in full."""
import json
import os

from video_forge import studio_store as store

KEYS = ("openrouter", "gemini", "groq")
DEFAULTS = {
    "ollama_model": "",
    "vision_model": "",
    "openrouter_key": "",
    "gemini_key": "",
    "groq_key": "",
    "openrouter_model": "openrouter/free",
    "gemini_model": "gemini-2.0-flash",
    "groq_model": "llama-3.3-70b-versatile",
}


def path():
    return store.ROOT / "settings.json"


def load():
    file = path()
    if not file.is_file():
        return dict(DEFAULTS)
    try:
        data = json.loads(file.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return dict(DEFAULTS)
    return {**DEFAULTS, **{k: data[k] for k in DEFAULTS if k in data and isinstance(data[k], str)}}


def save(update):
    data = load()
    for key, value in update.items():
        if key not in DEFAULTS or not isinstance(value, str):
            raise ValueError("Unknown setting")
        data[key] = value.strip()
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text(json.dumps(data, indent=2), encoding="utf8")
    return public()


def key(name):
    env = os.environ.get(f"VF_{name.upper()}_API_KEY") or os.environ.get(f"{name.upper()}_API_KEY")
    return env or load().get(f"{name}_key", "")


def public():
    data = load()
    return {
        "ollama_model": data["ollama_model"],
        "vision_model": data["vision_model"],
        "openrouter_model": data["openrouter_model"],
        "gemini_model": data["gemini_model"],
        "groq_model": data["groq_model"],
        **{f"has_{name}": bool(key(name)) for name in KEYS},
    }
