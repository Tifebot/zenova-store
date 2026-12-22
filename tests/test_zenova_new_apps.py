import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES_LIB = ROOT / "zenova-files-app/usr/lib/zenova-files"
BROWSER_LIB = ROOT / "zenova-browser-app/usr/lib/zenova-browser"

# Exercise pure helpers on CI without requiring a desktop session or GTK.
gi = types.ModuleType("gi")
gi.require_version = lambda *_args: None
repository = types.ModuleType("gi.repository")
class _Window: pass
repository.Adw = types.SimpleNamespace(ApplicationWindow=_Window)
repository.Gtk = types.SimpleNamespace()
repository.Gio = types.SimpleNamespace()
repository.WebKit = types.SimpleNamespace()
gi.repository = repository
sys.modules.setdefault("gi", gi)
sys.modules.setdefault("gi.repository", repository)

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

files_core = load_module("zenova_files_test", FILES_LIB / "zenova_files.py")
browser_core = load_module("zenova_browser_test", BROWSER_LIB / "zenova_browser.py")

class NewZenovaAppTests(unittest.TestCase):
    def test_file_size_formatting(self):
        self.assertEqual(files_core.human_size(0), "0 B")
        self.assertEqual(files_core.human_size(1024), "1.0 KB")

    def test_copy_file_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.txt"
            target = root / "target.txt"
            source.write_text("source")
            target.write_text("keep")
            with self.assertRaises(FileExistsError):
                files_core.copy_or_move(source, target)
            self.assertEqual(target.read_text(), "keep")

    def test_copy_folder_cannot_nest_inside_itself(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "folder"
            source.mkdir()
            (source / "item.txt").write_text("content")
            with self.assertRaises(ValueError):
                files_core.copy_or_move(source, source / "nested" / "copy")

    def test_move_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.txt"
            target = Path(directory) / "target.txt"
            source.write_text("content")
            files_core.copy_or_move(source, target, move=True)
            self.assertFalse(source.exists())
            self.assertEqual(target.read_text(), "content")

    def test_browser_address_normalisation(self):
        self.assertEqual(browser_core.normalise_address("example.com"), "https://example.com")
        self.assertEqual(browser_core.normalise_address("hello world"), "https://duckduckgo.com/?q=hello%20world")
        self.assertEqual(browser_core.normalise_address("https://example.com"), "https://example.com")

    def test_browser_storage_ignores_invalid_json(self):
        with tempfile.TemporaryDirectory() as directory:
            old = browser_core.DATA_DIR
            browser_core.DATA_DIR = Path(directory)
            try:
                (Path(directory) / "history.json").write_text("{broken")
                self.assertEqual(browser_core.read_json("history.json", []), [])
                browser_core.write_json("history.json", [{"uri": "https://example.com"}])
                self.assertEqual(browser_core.read_json("history.json", []), [{"uri": "https://example.com"}])
            finally:
                browser_core.DATA_DIR = old

if __name__ == "__main__":
    unittest.main()
