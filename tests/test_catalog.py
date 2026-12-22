"""Tests for AppStream and merged owner catalogues; fixtures are synthetic."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zenova_store.catalog import (
    App, _merge_online_apps, filter_apps, iter_catalogue, load_catalogue,
)


class CatalogueTests(unittest.TestCase):
    def test_reads_desktop_application_metadata(self) -> None:
        xml = """<?xml version="1.0"?>
<components>
  <component type="desktop-application">
    <id>org.example.Editor</id>
    <name>Example Editor</name>
    <summary>A small text editor</summary>
    <pkgname>example-editor</pkgname>
    <categories><category>Utility</category><category>TextEditor</category></categories>
  </component>
  <component type="console-application">
    <id>org.example.Cli</id><name>CLI Tool</name>
  </component>
</components>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.xml"
            path.write_text(xml, encoding="utf-8")
            apps = list(iter_catalogue([path]))
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].app_id, "org.example.Editor")
        self.assertEqual(apps[0].name, "Example Editor")
        self.assertEqual(apps[0].package, "example-editor")
        self.assertEqual(apps[0].categories, ("Utility", "TextEditor"))

    def test_skips_invalid_and_duplicate_components(self) -> None:
        xml = """<components>
  <component type="desktop-application"><id>org.example.One</id><name>One</name></component>
  <component type="desktop-application"><id>org.example.One</id><name>Duplicate</name></component>
  <component type="desktop-application"><name>Missing ID</name></component>
</components>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.xml"
            path.write_text(xml, encoding="utf-8")
            apps = list(iter_catalogue([path]))
        self.assertEqual([app.name for app in apps], ["One"])

    def test_ignores_unreadable_catalogue(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.xml"
            self.assertEqual(list(iter_catalogue([missing])), [])

    def test_discover_filter_keeps_installed_feed_entries_visible(self) -> None:
        installed_app = App(
            app_id="name.zenova.Notes", name="Zenova Notes",
            summary="A notes application", package="zenova-notes",
            categories=("Utility",), download_url="https://example.invalid/notes.deb",
        )
        self.assertEqual(filter_apps([installed_app]), [installed_app])
        self.assertEqual(filter_apps([installed_app], "notes", "Utility"), [installed_app])

    def test_merge_deduplicates_by_app_id_and_package(self) -> None:
        primary = App(
            "name.zenova.Notes", "Zenova Notes", "Notes", "zenova-notes",
            download_url="https://tifebot.invalid/notes.deb",
        )
        duplicate_id = App(
            "name.zenova.Notes", "Notes duplicate", "Duplicate", "zenova-notes-new",
            download_url="https://isaacog.invalid/notes.deb",
        )
        duplicate_package = App(
            "name.zenova.OtherNotes", "Other Notes", "Same package", "ZENOVA-NOTES",
            download_url="https://isaacog.invalid/other.deb",
        )
        unique = App(
            "name.zenova.Reader", "Zenova Reader", "Reader", "zenova-reader",
            download_url="https://isaacog.invalid/reader.deb",
        )
        merged = _merge_online_apps([[primary], [duplicate_id, duplicate_package, unique]])
        self.assertEqual([app.app_id for app in merged], [
            "name.zenova.Notes", "name.zenova.Reader",
        ])
        self.assertEqual(merged[0].download_url, primary.download_url)

    def test_load_catalogue_fetches_only_tifebot_and_keeps_unique_apps(self) -> None:
        first_app = App(
            "name.zenova.Notes", "Zenova Notes", "Notes", "zenova-notes",
            version="1.0", download_url="https://tifebot.invalid/notes.deb",
            sha256="a" * 64,
        )
        duplicate_id = App(
            "NAME.ZENOVA.NOTES", "Duplicate Notes", "Duplicate", "zenova-notes-copy",
            version="1.0", download_url="https://tifebot.invalid/duplicate.deb",
            sha256="b" * 64,
        )
        duplicate_package = App(
            "name.zenova.Other", "Other Notes", "Same package", "ZENOVA-NOTES",
            version="1.0", download_url="https://tifebot.invalid/other.deb",
            sha256="c" * 64,
        )
        unique_app = App(
            "name.zenova.Reader", "Zenova Reader", "Reader", "zenova-reader",
            version="1.0", download_url="https://tifebot.invalid/reader.deb",
            sha256="d" * 64,
        )
        with patch("zenova_store.catalog.iter_catalogue", return_value=[]), \
             patch("zenova_store.catalog.load_online_apps",
                   return_value=[first_app, duplicate_id, duplicate_package, unique_app]) as loader:
            apps, error = load_catalogue()
        loader.assert_called_once_with("Tifebot/zenova-store")
        self.assertEqual(
            [app.app_id for app in apps],
            ["name.zenova.Notes", "name.zenova.Reader"],
        )
        self.assertEqual(error, "")

    def test_load_catalogue_merges_local_metadata_by_package_without_duplicates(self) -> None:
        local_app = App(
            "NAME.ZENOVA.NOTES", "Local Notes Name", "Local summary",
            "ZENOVA-NOTES", icon="notes-symbolic", categories=("Utility",),
        )
        online_app = App(
            "name.zenova.Notes", "Zenova Notes", "Online summary",
            "zenova-notes", version="2.0",
            download_url="https://tifebot.invalid/notes.deb", sha256="a" * 64,
        )
        with patch("zenova_store.catalog.iter_catalogue", return_value=[local_app]), \
             patch("zenova_store.catalog.load_online_apps", return_value=[online_app]):
            apps, error = load_catalogue()
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].name, "Local Notes Name")
        self.assertEqual(apps[0].package, "zenova-notes")
        self.assertEqual(apps[0].download_url, online_app.download_url)
        self.assertEqual(apps[0].version, "2.0")
        self.assertEqual(error, "")

    def test_load_catalogue_reports_tifebot_failure(self) -> None:
        with patch("zenova_store.catalog.iter_catalogue", return_value=[]), \
             patch("zenova_store.catalog.load_online_apps",
                   side_effect=OSError("no release")) as loader:
            apps, error = load_catalogue()
        loader.assert_called_once_with("Tifebot/zenova-store")
        self.assertEqual(apps, [])
        self.assertIn("Tifebot/zenova-store", error)
        self.assertIn("no release", error)


if __name__ == "__main__":
    unittest.main()
