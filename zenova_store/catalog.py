"""Read local AppStream metadata and the verified Zenova online test catalogue."""
from __future__ import annotations

import gzip
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class App:
    app_id: str
    name: str
    summary: str
    package: str = ""
    icon: str = "application-x-executable"
    categories: tuple[str, ...] = ()
    version: str = ""
    download_url: str = ""
    sha256: str = ""


CATALOG_GLOBS = (
    "/var/lib/swcatalog/xml/*.xml.gz",
    "/var/lib/swcatalog/xml/*.xml",
    "/usr/share/metainfo/*.metainfo.xml",
    "/usr/share/appdata/*.appdata.xml",
)
ONLINE_RELEASE_API = (
    "https://api.github.com/repos/Tifebot/zenova-store/releases/"
    "tags/zenova-store-apps-test"
)
USER_AGENT = "Zenova-Store/0.1.4"


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _component(element: ET.Element) -> App | None:
    kind = element.attrib.get("type", "")
    if kind not in {"desktop-application", "desktop"}:
        return None
    app_id = _text(element.find("id"))
    name = _text(element.find("name"))
    if not app_id or not name:
        return None
    summary = _text(element.find("summary"))
    package = _text(element.find("pkgname"))
    icon_element = element.find("icon")
    icon = _text(icon_element) or "application-x-executable"
    categories_element = element.find("categories")
    categories = tuple(
        value for value in (
            _text(item) for item in (
                categories_element.findall("category")
                if categories_element is not None else []
            )
        ) if value
    )
    return App(app_id, name, summary, package, icon, categories)


def _open_xml(path: Path):
    return gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")


def iter_catalogue(paths: Iterable[Path] | None = None) -> Iterable[App]:
    """Yield valid desktop application components from installed AppStream XML."""
    if paths is None:
        found: dict[str, Path] = {}
        for pattern in CATALOG_GLOBS:
            for path in Path("/").glob(pattern.lstrip("/")):
                found[str(path)] = path
        paths = (found[key] for key in sorted(found))
    seen: set[str] = set()
    for path in paths:
        try:
            with _open_xml(path) as stream:
                for _, element in ET.iterparse(stream, events=("end",)):
                    if element.tag.rsplit("}", 1)[-1] == "component":
                        app = _component(element)
                        if app and app.app_id not in seen:
                            seen.add(app.app_id)
                            yield app
                        element.clear()
        except (OSError, EOFError, ET.ParseError):
            continue


def load_online_apps(timeout: int = 8) -> list[App]:
    """Load the isolated prerelease catalogue; require GitHub's SHA-256 asset digest."""
    request = urllib.request.Request(
        ONLINE_RELEASE_API,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        release = json.loads(response.read(1024 * 1024 + 1))
    if len(json.dumps(release)) > 1024 * 1024:
        raise ValueError("The Zenova online catalogue response is too large.")
    if release.get("draft") or not release.get("prerelease"):
        raise ValueError("The Zenova test catalogue is not a prerelease.")
    assets = {
        item.get("name"): item for item in release.get("assets", [])
        if isinstance(item, dict)
    }
    catalogue_asset = assets.get("catalog.json")
    if not catalogue_asset or not catalogue_asset.get("browser_download_url"):
        raise ValueError("The test release does not contain catalog.json.")
    checksums: dict[str, str] = {}
    checksum_asset = assets.get("SHA256SUMS")
    if checksum_asset and checksum_asset.get("browser_download_url"):
        request = urllib.request.Request(
            checksum_asset["browser_download_url"],
            headers={"User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            checksum_payload = response.read(32 * 1024 + 1)
        if len(checksum_payload) > 32 * 1024:
            raise ValueError("The Zenova package checksum list exceeds the size limit.")
        for line in checksum_payload.decode("utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and len(parts[0]) == 64:
                checksums[parts[1].lstrip("*")] = parts[0].lower()
    request = urllib.request.Request(
        catalogue_asset["browser_download_url"],
        headers={"User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(256 * 1024 + 1)
    if len(payload) > 256 * 1024:
        raise ValueError("The Zenova online catalogue exceeds the size limit.")
    catalogue = json.loads(payload)
    if catalogue.get("schema") != 1:
        raise ValueError("Unsupported Zenova online catalogue schema.")
    result = []
    for item in catalogue.get("apps", [catalogue]):
        if not isinstance(item, dict):
            continue
        asset = assets.get(item.get("asset"))
        digest = asset.get("digest", "") if asset else ""
        if not asset or not asset.get("browser_download_url"):
            continue
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            digest = checksums.get(str(item.get("asset", "")), "")
            if digest:
                digest = "sha256:" + digest
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            continue
        package = item.get("package", "")
        app_id = item.get("app_id", "")
        name = item.get("name", "")
        version = item.get("version", "")
        if not all(isinstance(v, str) and v for v in (package, app_id, name, version)):
            continue
        if not package.replace("-", "").replace("+", "").replace(".", "").isalnum():
            continue
        result.append(App(
            app_id=app_id,
            name=name,
            summary=str(item.get("summary", "")),
            package=package,
            icon=str(item.get("icon", "application-x-executable")),
            categories=tuple(
                value for value in item.get("categories", [])
                if isinstance(value, str)
            ),
            version=version,
            download_url=asset["browser_download_url"],
            sha256=digest.partition(":")[2],
        ))
    return result


def load_catalogue() -> tuple[list[App], str]:
    """Merge local AppStream and the verified online feed, retaining feed errors."""
    local = {app.app_id: app for app in iter_catalogue()}
    error = ""
    try:
        online = load_online_apps()
        if not online:
            error = "The online release contains no valid installable applications."
    except (OSError, ValueError, json.JSONDecodeError, TimeoutError) as exc:
        online = []
        error = f"{type(exc).__name__}: {exc}"

    # Local AppStream remains authoritative for display metadata. Online
    # descriptors provide verified download URLs and versions for transactions.
    for app in online:
        if app.app_id in local:
            existing = local[app.app_id]
            local[app.app_id] = App(
                existing.app_id, existing.name, existing.summary,
                existing.package or app.package, existing.icon,
                existing.categories or app.categories, app.version,
                app.download_url, app.sha256,
            )
        else:
            local[app.app_id] = app

    return sorted(local.values(), key=lambda app: app.name.casefold()), error


def filter_apps(
    apps: Iterable[App], query: str = "", category: str = ""
) -> list[App]:
    """Filter catalogue entries without hiding apps that are already installed."""
    needle = query.casefold().strip()
    selected_category = category.casefold().strip()
    matches = []
    for app in apps:
        haystack = " ".join((app.app_id, app.name, app.summary, app.package)).casefold()
        if needle and needle not in haystack:
            continue
        if selected_category and selected_category not in {
            item.casefold() for item in app.categories
        }:
            continue
        matches.append(app)
    return matches


def search_apps(query: str = "", category: str = "") -> list[App]:
    """Search local AppStream plus the separately verified Zenova online feed."""
    apps, _error = load_catalogue()
    return filter_apps(apps, query, category)
