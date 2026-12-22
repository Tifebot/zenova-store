"""Zenova Files — lightweight GTK4 file manager."""
from __future__ import annotations
import os
import shutil
import subprocess
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

APP_ID = "name.zenova.Files"

def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return "—"

def open_path(path: Path) -> None:
    Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)

def copy_or_move(source: Path, destination: Path, move: bool = False) -> Path:
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if source == destination or destination.exists():
        raise FileExistsError("The destination already exists or is the source itself.")
    if source.is_dir() and destination.is_relative_to(source):
        raise ValueError("A folder cannot be copied or moved inside itself.")
    if move:
        shutil.move(str(source), str(destination))
    elif source.is_dir():
        shutil.copytree(source, destination, symlinks=True)
    else:
        shutil.copy2(source, destination, follow_symlinks=False)
    return destination

class FilesWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Zenova Files", default_width=1080, default_height=700)
        self.current = Path.home()
        self.selected: Path | None = None
        self.clipboard: tuple[Path, bool] | None = None
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        header = Adw.HeaderBar()
        self.back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back to home")
        self.up = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Parent folder")
        self.refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh")
        header.pack_start(self.back)
        header.pack_start(self.up)
        header.pack_start(self.refresh)
        self.path_entry = Gtk.Entry(hexpand=True, placeholder_text="Enter a folder path")
        self.path_entry.set_text(str(self.current))
        header.set_title_widget(self.path_entry)
        root.append(header)
        tools = Gtk.Box(spacing=6, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        self.search = Gtk.SearchEntry(placeholder_text="Search this folder", hexpand=True)
        self.name_entry = Gtk.Entry(placeholder_text="New folder name / new name", width_chars=22)
        for label, callback in (("New folder", self.new_folder), ("Rename", self.rename),
                                ("Copy", self.copy), ("Cut", self.cut), ("Paste", self.paste),
                                ("Delete", self.delete_selected)):
            button = Gtk.Button(label=label)
            button.connect("clicked", callback)
            tools.append(button)
        tools.append(self.name_entry)
        tools.append(self.search)
        root.append(tools)
        self.status = Gtk.Label(xalign=0, margin_start=14, margin_bottom=6, css_classes=["dim-label"])
        root.append(self.status)
        self.listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, show_separators=True)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(self.listing)
        root.append(scroll)
        self.set_content(root)
        self.back.connect("clicked", lambda *_: self.navigate(Path.home()))
        self.up.connect("clicked", lambda *_: self.navigate(self.current.parent))
        self.refresh.connect("clicked", lambda *_: self.render())
        self.path_entry.connect("activate", lambda entry: self.navigate(Path(entry.get_text()).expanduser()))
        self.search.connect("search-changed", lambda *_: self.render())
        self.listing.connect("row-selected", self.select_row)
        self.listing.connect("row-activated", self.activate_row)
        self.navigate(self.current)

    def message(self, text):
        self.status.set_text(text)

    def navigate(self, path: Path):
        try:
            target = path.expanduser().resolve(strict=True)
            if not target.is_dir():
                raise NotADirectoryError(str(target))
            if not os.access(target, os.R_OK):
                raise PermissionError(str(target))
            self.current = target
            self.path_entry.set_text(str(target))
            self.selected = None
            self.render()
        except (OSError, RuntimeError) as exc:
            self.message(f"Cannot open folder: {exc}")

    def render(self):
        child = self.listing.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.listing.remove(child)
            child = nxt
        query = self.search.get_text().casefold()
        try:
            entries = sorted(self.current.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))
            visible = [p for p in entries if query in p.name.casefold()]
            for path in visible:
                row = Gtk.ListBoxRow()
                line = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
                icon = Gtk.Image.new_from_icon_name("folder-symbolic" if path.is_dir() else "text-x-generic-symbolic")
                icon.set_pixel_size(24)
                line.append(icon)
                label = Gtk.Label(label=path.name, xalign=0, hexpand=True)
                line.append(label)
                try:
                    info = "Folder" if path.is_dir() else human_size(path.stat().st_size)
                except OSError:
                    info = "Unavailable"
                line.append(Gtk.Label(label=info, css_classes=["dim-label"]))
                row.set_child(line)
                row.file_path = path
                self.listing.append(row)
            self.message(f"{len(visible)} items  ·  {self.current}")
        except OSError as exc:
            self.message(f"Cannot list this folder: {exc}")

    def select_row(self, _list, row):
        self.selected = getattr(row, "file_path", None) if row else None

    def activate_row(self, _list, row):
        path = getattr(row, "file_path", None)
        if path and path.is_dir():
            self.navigate(path)
        elif path:
            try:
                open_path(path)
            except Exception as exc:
                self.message(f"Could not open file: {exc}")

    def new_folder(self, *_):
        name = self.name_entry.get_text().strip()
        if not name or name in {".", ".."} or "/" in name or "\\" in name:
            self.message("Enter a valid folder name first.")
            return
        try:
            (self.current / name).mkdir()
            self.name_entry.set_text("")
            self.render()
        except OSError as exc:
            self.message(f"Could not create folder: {exc}")

    def rename(self, *_):
        name = self.name_entry.get_text().strip()
        if not self.selected or not name or name in {".", ".."} or "/" in name or "\\" in name:
            self.message("Select an item and enter a valid new name.")
            return
        try:
            self.selected.rename(self.selected.with_name(name))
            self.name_entry.set_text("")
            self.render()
        except OSError as exc:
            self.message(f"Rename failed: {exc}")

    def copy(self, *_):
        if self.selected:
            self.clipboard = (self.selected, False)
            self.message(f"Copied: {self.selected.name}")

    def cut(self, *_):
        if self.selected:
            self.clipboard = (self.selected, True)
            self.message(f"Ready to move: {self.selected.name}")

    def paste(self, *_):
        if not self.clipboard:
            self.message("Nothing to paste.")
            return
        source, move = self.clipboard
        target = self.current / source.name
        try:
            copy_or_move(source, target, move=move)
            if move:
                self.clipboard = None
            self.render()
        except OSError as exc:
            self.message(f"Paste failed: {exc}")

    def delete_selected(self, *_):
        if not self.selected:
            self.message("Select an item to move it to Trash.")
            return
        try:
            Gio.File.new_for_path(str(self.selected)).trash(None)
            self.selected = None
            self.render()
        except Exception as exc:
            self.message(f"Could not move item to Trash: {exc}")

def main():
    app = Adw.Application(application_id="name.zenova.Files")
    app.connect("activate", lambda a: (a.get_active_window() or FilesWindow(a)).present())
    return app.run(None)

if __name__ == "__main__":
    raise SystemExit(main())
