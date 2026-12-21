"""Tests for AppStream catalogue parsing; fixtures are synthetic XML, not catalogue entries."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zenova_store.catalog import App, filter_apps, iter_catalogue, load_catalogue, search_apps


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
            app_id="name.zenova.Notes",
            name="Zenova Notes",
            summary="A notes application",
            package="zenova-notes",
            categories=("Utility",),
            download_url="https://example.invalid/zenova-notes.deb",
        )
        self.assertEqual(filter_apps([installed_app]), [installed_app])
        self.assertEqual(
            filter_apps([installed_app], query="notes", category="Utility"),
            [installed_app],
        )

    def test_load_catalogue_preserves_local_apps_and_reports_feed_error(self) -> None:
        local_app = App(
            app_id="name.zenova.Local",
            name="Local Zenova App",
            summary="Installed locally",
            package="zenova-local",
        )
        with patch("zenova_store.catalog.iter_catalogue", return_value=[local_app]), \
             patch("zenova_store.catalog.load_online_apps", side_effect=OSError("offline")):
            apps, error = load_catalogue()
        self.assertEqual([app.app_id for app in apps], ["name.zenova.Local"])
        self.assertIn("offline", error)

    def test_load_catalogue_merges_verified_online_apps(self) -> None:
        online_app = App(
            app_id="name.zenova.Remote",
            name="Remote Zenova App",
            summary="Available online",
            package="zenova-remote",
            version="1.0.0",
            download_url="https://example.invalid/app.deb",
            sha256="a" * 64,
        )
        with patch("zenova_store.catalog.iter_catalogue", return_value=[]), \
             patch("zenova_store.catalog.load_online_apps", return_value=[online_app]):
            apps, error = load_catalogue()
        self.assertEqual([app.app_id for app in apps], ["name.zenova.Remote"])
        self.assertEqual(error, "")


if __name__ == "__main__":
    unittest.main()
