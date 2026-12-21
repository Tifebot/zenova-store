"""Packaging checks for the Zenova Store launcher and bundled catalogue icons."""
from __future__ import annotations

import configparser
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


class PackagingMetadataTests(unittest.TestCase):
    def test_desktop_file_matches_application_id_and_display_name(self) -> None:
        desktop_path = Path("debian/name.zenova.Store.desktop")
        self.assertTrue(desktop_path.is_file())
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(desktop_path, encoding="utf-8")
        entry = parser["Desktop Entry"]
        self.assertEqual(entry["Name"], "Zenova Store")
        self.assertEqual(entry["StartupWMClass"], "name.zenova.Store")
        self.assertEqual(entry["X-GNOME-Application-ID"], "name.zenova.Store")
        self.assertFalse(Path("debian/zenova-store.desktop").exists())

    def test_svg_icon_loader_is_installed(self) -> None:
        control = Path("debian/control").read_text(encoding="utf-8")
        self.assertIn("librsvg2-common", control)

    def test_all_online_zenova_apps_have_bundled_valid_icons(self) -> None:
        packages = (
            "zenova-hello",
            "zenova-notes",
            "zenova-care",
            "zenova-wallpapers",
        )
        install_manifest = Path("debian/zenova-store.install").read_text(
            encoding="utf-8"
        )
        self.assertIn("data/icons/*.svg usr/share/zenova-store/icons/", install_manifest)
        for package in packages:
            icon_path = Path("data/icons") / f"{package}.svg"
            self.assertTrue(icon_path.is_file(), str(icon_path))
            root = ET.parse(icon_path).getroot()
            self.assertEqual(root.tag.rsplit("}", 1)[-1], "svg")


if __name__ == "__main__":
    unittest.main()
