"""Catalogue loading and verified downloads. No GTK imports."""
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

BASE = os.environ.get("ZENOVA_WALLPAPERS_URL",
    "https://raw.githubusercontent.com/Tifebot/zenova-store/main/gallery-content")
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "zenova-wallpapers"
SAVED = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "zenova-wallpapers"
LIMIT = 15 * 1024 * 1024


def valid(item):
    return (isinstance(item, dict)
            and re.fullmatch(r"[a-z0-9-]{1,60}", str(item.get("id", ""))) is not None
            and re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))) is not None
            and type(item.get("size")) is int and 0 < item["size"] <= LIMIT
            and all(isinstance(item.get(k), str) for k in ("name", "category", "credit")))


def fetch(path, limit=LIMIT):
    with urllib.request.urlopen(f"{BASE}/{path}", timeout=20) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File is larger than allowed")
    return data


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(data)
    part.replace(path)


def catalogue():
    """Return (items, offline)."""
    cached = CACHE / "catalogue.json"
    try:
        data = fetch("catalogue.json", 1024 * 1024)
        items = [i for i in json.loads(data) if valid(i)]
        write(cached, data)
        return items, False
    except (OSError, ValueError, TypeError):
        try:
            return [i for i in json.loads(cached.read_bytes()) if valid(i)], True
        except (OSError, ValueError, TypeError):
            return [], True


def thumbnail(item):
    path = CACHE / f"{item['id']}.jpg"
    if not path.exists():
        write(path, fetch(f"thumbs/{item['id']}.jpg", 512 * 1024))
    return path


def saved_path(item):
    return SAVED / f"{item['id']}.jpg"


def download(item):
    data = fetch(f"full/{item['id']}.jpg")
    if hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("Download did not match its checksum. Nothing was saved.")
    write(saved_path(item), data)
