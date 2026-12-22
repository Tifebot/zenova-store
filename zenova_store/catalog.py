"""Read local AppStream metadata and the verified Tifebot Zenova catalogue."""
from __future__ import annotations

import gzip
import json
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
ONLINE_CATALOGUES = ("Tifebot/zenova-store",)
USER_AGENT = "Zenova-Store/0.1.5"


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


def load_online_apps(repository: str, timeout: int = 8) -> list[App]:
    """Load one owner's prerelease catalogue and require verified package digests."""
    if repository not in ONLINE_CATALOGUES:
        raise ValueError(f"Untrusted Zenova catalogue source: {repository}")
    release_url = (
        f"https://api.github.com/repos/{repository}/releases/"
        "tags/zenova-store-apps-test"
    )
    request = urllib.request.Request(
        release_url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        release = json.loads(response.read(1024 * 1024 + 1))
    if len(json.dumps(release)) > 1024 * 1024:
        raise ValueError(f"{repository}: catalogue release response is too large.")
    if release.get("draft") or not release.get("prerelease"):
        raise ValueError(f"{repository}: test catalogue is not a prerelease.")
    assets = {
        item.get("name"): item for item in release.get("assets", [])
        if isinstance(item, dict)
    }
    catalogue_asset = assets.get("catalog.json")
    if not catalogue_asset or not catalogue_asset.get("browser_download_url"):
        raise ValueError(f"{repository}: release has no catalog.json.")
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
            raise ValueError(f"{repository}: package checksum list exceeds the size limit.")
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
        raise ValueError(f"{repository}: online catalogue exceeds the size limit.")
    catalogue = json.loads(payload)
    if catalogue.get("schema") != 1:
        raise ValueError(f"{repository}: unsupported online catalogue schema.")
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


def _merge_online_apps(feeds: Iterable[Iterable[App]]) -> list[App]:
    """Keep the first verified copy of each app ID or package across all feeds."""
    merged: list[App] = []
    seen_ids: set[str] = set()
    seen_packages: set[str] = set()
    for feed in feeds:
        for app in feed:
            app_id = app.app_id.casefold().strip()
            package = app.package.casefold().strip()
            if (app_id and app_id in seen_ids) or (package and package in seen_packages):
                continue
            if app_id:
                seen_ids.add(app_id)
            if package:
                seen_packages.add(package)
            merged.append(app)
    return merged


def load_catalogue() -> tuple[list[App], str]:
    """Load Tifebot's verified online feed and merge local metadata without duplicates."""
    local_apps = list(iter_catalogue())
    unique_local: list[App] = []
    seen_ids: set[str] = set()
    seen_packages: set[str] = set()
    for app in local_apps:
        app_id = app.app_id.casefold().strip()
        package = app.package.casefold().strip()
        if (app_id and app_id in seen_ids) or (package and package in seen_packages):
            continue
        if app_id:
            seen_ids.add(app_id)
        if package:
            seen_packages.add(package)
        unique_local.append(app)

    errors: list[str] = []
    try:
        # Tifebot is the single source of installable applications.
        online = _merge_online_apps([load_online_apps("Tifebot/zenova-store")])
    except (OSError, ValueError, json.JSONDecodeError, TimeoutError) as exc:
        online = []
        errors.append(f"Tifebot/zenova-store: {type(exc).__name__}: {exc}")

    if not online and not errors:
        errors.append("Tifebot's online catalogue returned no valid installable applications.")

    # Enrich matching local AppStream entries with the verified Tifebot
    # download URL. Match case-insensitively by app ID OR package name so
    # alternate metadata casing cannot create a second card for one app.
    for app in online:
        app_id = app.app_id.casefold().strip()
        package = app.package.casefold().strip()
        match_index = next(
            (
                index for index, existing in enumerate(unique_local)
                if (
                    app_id and existing.app_id.casefold().strip() == app_id
                ) or (
                    package and existing.package.casefold().strip() == package
                )
            ),
            None,
        )
        if match_index is None:
            unique_local.append(app)
            continue

        existing = unique_local[match_index]
        unique_local[match_index] = App(
            app.app_id,
            existing.name or app.name,
            existing.summary or app.summary,
            app.package,
            existing.icon or app.icon,
            existing.categories or app.categories,
            app.version,
            app.download_url,
            app.sha256,
        )

    return sorted(unique_local, key=lambda app: app.name.casefold()), "; ".join(errors)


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
    """Search local AppStream plus both verified Zenova online feeds."""
    apps, _error = load_catalogue()
    return filter_apps(apps, query, category)
