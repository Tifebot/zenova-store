import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StoreAssetTests(unittest.TestCase):
    def test_feed_has_description_and_verified_screenshots(self):
        cwd = os.getcwd()
        os.chdir(ROOT)
        self.addCleanup(os.chdir, cwd)
        sys.path.insert(0, str(ROOT / "tools"))
        import build_feed
        apps = build_feed.build_feed()
        self.assertEqual(len(apps), 8)
        for app in apps:
            self.assertGreaterEqual(len(app["description"]), 40, app["name"])
            if app["app_id"] in {"name.zenova.Files", "name.zenova.Browser"}:
                self.assertEqual(app["screenshots"], [])
            else:
                self.assertTrue(app["screenshots"], app["name"])
            for shot in app["screenshots"]:
                self.assertTrue((ROOT / "dist" / shot["asset"]).is_file())

    def test_missing_description_fails_closed(self):
        os.chdir(ROOT)
        sys.path.insert(0, str(ROOT / "tools"))
        import build_feed
        with self.assertRaises(ValueError):
            build_feed.read_store_assets("does-not-exist")


if __name__ == "__main__":
    unittest.main()
