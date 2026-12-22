#!/usr/bin/env python3
"""Build app Debian packages and a feed with separately checksummed SVG icons."""
from __future__ import annotations

import configparser
import hashlib
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path


APP_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,180}$")


def read_control(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line[0].isspace() and ": " in line:
            key, value = line.split(": ", 1)
            values[key] = value
    return values


def read_desktop(path: Path) -> dict[str, str]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    if not parser.read(path, encoding="utf-8") or "Desktop Entry" not in parser:
        raise ValueError(f"{path}: missing [Desktop Entry]")
    return dict(parser["Desktop Entry"])


def validate_app(root: Path) -> tuple[dict[str, str], dict[str, str], Path, str]:
    """Fail closed if the launcher, GTK ID, icon or cache hooks disagree."""
    control_path = root / "DEBIAN/control"
    if not control_path.is_file():
        raise ValueError(f"{root}: missing DEBIAN/control")
    control = read_control(control_path)
    package = control.get("Package", "")
    version = control.get("Version", "")
    if not package or not version:
        raise ValueError(f"{root}: package name/version is missing")

    desktop_dir = root / "usr/share/applications"
    desktop_files = sorted(desktop_dir.glob("*.desktop"))
    if len(desktop_files) != 1:
        raise ValueError(f"{root}: expected exactly one main .desktop launcher, found {len(desktop_files)}")
    desktop = desktop_files[0]
    entry = read_desktop(desktop)
    app_id = desktop.stem
    human_name = entry.get("Name", "").strip()
    if not APP_ID_RE.fullmatch(app_id):
        raise ValueError(f"{desktop}: invalid application ID {app_id!r}")
    if not human_name or human_name == app_id:
        raise ValueError(f"{desktop}: Name must be a human-readable application name")
    if entry.get("Type") != "Application":
        raise ValueError(f"{desktop}: Type must be Application")
    if entry.get("Icon") != app_id:
        raise ValueError(f"{desktop}: Icon must equal the desktop/application ID {app_id}")
    if entry.get("StartupWMClass") != app_id:
        raise ValueError(f"{desktop}: StartupWMClass must equal {app_id}")

    icon_path = root / "usr/share/icons/hicolor/scalable/apps" / f"{app_id}.svg"
    if not icon_path.is_file():
        raise ValueError(f"{root}: missing icon at {icon_path}")
    icon_root = ET.parse(icon_path).getroot()
    if icon_root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError(f"{icon_path}: icon is not an SVG")

    postinst = root / "DEBIAN/postinst"
    postrm = root / "DEBIAN/postrm"
    for script in (postinst, postrm):
        if not script.is_file() or "gtk-update-icon-cache" not in script.read_text(encoding="utf-8"):
            raise ValueError(f"{root}: {script.name} must refresh the hicolor icon cache")

    source_files = list((root / "usr").rglob("*.py"))
    bin_dir = root / "usr/bin"
    if bin_dir.exists():
        source_files.extend(path for path in bin_dir.iterdir() if path.is_file())
    source_text = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in source_files if path.is_file()
    )
    application_id_patterns = (
        rf"application_id\s*=\s*[\"']{re.escape(app_id)}[\"']",
        rf"window\(\s*[\"']{re.escape(app_id)}[\"']\s*,",
    )
    if not any(re.search(pattern, source_text) for pattern in application_id_patterns):
        raise ValueError(f"{root}: GTK/Adw application_id must be exactly {app_id}")
    title_patterns = (
        rf'title\s*=\s*["\']{re.escape(human_name)}["\']',
        rf'window\(\s*["\']{re.escape(app_id)}["\']\s*,\s*["\']{re.escape(human_name)}["\']',
    )
    if not any(re.search(pattern, source_text) for pattern in title_patterns):
        raise ValueError(f"{root}: application window title must be {human_name!r}, not its app ID")
    return control, entry, icon_path, app_id


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def read_store_assets(package: str) -> tuple[str, list[Path]]:
    """Return the Store description and PNG screenshots for a package, failing closed."""
    folder = Path("store-assets") / package
    text_path = folder / "description.txt"
    if not text_path.is_file():
        raise ValueError(f"{package}: missing store-assets/{package}/description.txt")
    description = " ".join(text_path.read_text(encoding="utf-8").split())
    if not 40 <= len(description) <= 600:
        raise ValueError(f"{package}: description must be 40 to 600 characters")
    shots = sorted((folder / "screenshots").glob("*.png"))
    # Early catalogue entries may precede the first verified desktop screenshot.
    # Keep the screenshot list empty rather than publishing a misleading mockup.
    for shot in shots[:4]:
        data = shot.read_bytes()
        if not data.startswith(PNG_MAGIC) or len(data) > 1_500_000:
            raise ValueError(f"{shot}: must be a PNG under 1.5 MB")
    return description, shots[:4]


def build_feed() -> list[dict]:
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    apps: list[dict] = []
    roots = sorted(set([Path("test-app"), *Path(".").glob("*-app")]))
    for root in roots:
        if not root.exists():
            continue
        control, entry, icon_path, app_id = validate_app(root)
        for script in (root / "DEBIAN/postinst", root / "DEBIAN/postrm"):
            script.chmod(0o755)
        for binary in (root / "usr/bin").iterdir():
            if binary.is_file():
                binary.chmod(0o755)

        asset = f"{control['Package']}_{control['Version']}_all.deb"
        subprocess.run(
            ["dpkg-deb", "--build", "--root-owner-group", str(root), str(dist / asset)],
            check=True,
        )
        description, shots = read_store_assets(control["Package"])
        screenshot_entries = []
        for number, shot in enumerate(shots, 1):
            shot_asset = f"{app_id}-screenshot-{number}.png"
            shutil.copyfile(shot, dist / shot_asset)
            screenshot_entries.append({"asset": shot_asset, "sha256": hashlib.sha256(shot.read_bytes()).hexdigest()})
        icon_asset = f"{app_id}.svg"
        icon_destination = dist / icon_asset
        icon_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(icon_path, icon_destination)
        icon_sha256 = hashlib.sha256(icon_destination.read_bytes()).hexdigest()
        apps.append({
            "name": entry["Name"],
            "app_id": app_id,
            "package": control["Package"],
            "version": control["Version"],
            "summary": entry.get("Comment", control.get("Description", "")),
            "categories": [value for value in entry.get("Categories", "Utility").split(";") if value],
            "icon": app_id,
            "asset": asset,
            "icon_asset": icon_asset,
            "icon_sha256": icon_sha256,
            "description": description,
            "screenshots": screenshot_entries,
        })

    catalogue = {"schema": 2, "apps": apps}
    (dist / "catalog.json").write_text(json.dumps(catalogue, indent=2) + "\n", encoding="utf-8")
    return apps


if __name__ == "__main__":
    build_feed()
