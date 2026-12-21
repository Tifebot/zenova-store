"""GTK4/Libadwaita interface for Zenova Wallpapers."""
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from zenova_gallery import library


def background(work, done):
    def run():
        try:
            result, error = work(), None
        except Exception as exc:  # reported in the UI
            result, error = None, exc
        GLib.idle_add(lambda: done(result, error) and False)
    threading.Thread(target=run, daemon=True).start()


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Zenova Wallpapers", default_width=980, default_height=640)
        self.items = []
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header = Adw.HeaderBar()
        self.search = Gtk.SearchEntry(placeholder_text="Search wallpapers", width_chars=28)
        header.set_title_widget(self.search)
        self.category = Gtk.DropDown.new_from_strings(["All"])
        self.only_saved = Gtk.ToggleButton(label="Downloaded")
        header.pack_start(self.category)
        header.pack_end(self.only_saved)
        root.append(header)
        self.status = Gtk.Label(label="Loading…", xalign=0, wrap=True, margin_start=12, margin_top=8)
        root.append(self.status)
        self.grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                valign=Gtk.Align.START, max_children_per_line=5,
                                row_spacing=12, column_spacing=12, margin_top=12,
                                margin_bottom=12, margin_start=12, margin_end=12)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(self.grid)
        root.append(scroll)
        self.set_content(root)
        self.search.connect("search-changed", lambda *_: self.render())
        self.category.connect("notify::selected", lambda *_: self.render())
        self.only_saved.connect("toggled", lambda *_: self.render())
        background(library.catalogue, self.loaded)

    def loaded(self, result, error):
        if error:
            self.status.set_label(f"Could not load wallpapers: {error}")
            return
        self.items, offline = result
        names = ["All"] + sorted({i["category"] for i in self.items})
        self.category.set_model(Gtk.StringList.new(names))
        if offline:
            self.status.set_label("Offline. Downloaded wallpapers still work." if self.items
                                  else "Cannot reach the wallpaper list. Check your connection and reopen.")
        else:
            self.status.set_label(f"{len(self.items)} wallpapers")
        self.render()

    def render(self):
        self.grid.remove_all()
        query = self.search.get_text().casefold()
        selected = self.category.get_selected_item()
        category = selected.get_string() if selected else "All"
        for item in self.items:
            if (query not in item["name"].casefold()
                    or category not in ("All", item["category"])
                    or (self.only_saved.get_active() and not library.saved_path(item).exists())):
                continue
            self.grid.append(self.card(item))

    def card(self, item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, height_request=110, width_request=196)
        background(lambda: library.thumbnail(item),
                   lambda path, error: path and picture.set_filename(str(path)))
        box.append(picture)
        box.append(Gtk.Label(label=item["name"], xalign=0))
        info = f"{item['category']}, {item['size'] / 1024:.0f} KB. {item['credit']}"
        box.append(Gtk.Label(label=info, xalign=0, wrap=True, max_width_chars=28, css_classes=["caption", "dim-label"]))
        row = Gtk.Box(spacing=6)
        if library.saved_path(item).exists():
            for label, schema in (("Set desktop", "background"), ("Set lock screen", "screensaver")):
                button = Gtk.Button(label=label)
                button.connect("clicked", self.apply, item, schema)
                row.append(button)
        else:
            button = Gtk.Button(label="Download")
            button.connect("clicked", self.get, item)
            row.append(button)
        box.append(row)
        return box

    def get(self, button, item):
        button.set_sensitive(False)
        button.set_label("Downloading…")

        def done(_result, error):
            self.status.set_label(f"Download failed: {error}" if error else f"Downloaded {item['name']}")
            self.render()
        background(lambda: library.download(item), done)

    def apply(self, _button, item, schema):
        name = f"org.gnome.desktop.{schema}"
        if not Gio.SettingsSchemaSource.get_default().lookup(name, True):
            self.status.set_label("This desktop does not support that setting.")
            return
        settings = Gio.Settings.new(name)
        uri = library.saved_path(item).as_uri()
        ok = settings.set_string("picture-uri", uri)
        if schema == "background":
            ok = settings.set_string("picture-uri-dark", uri) and ok
        Gio.Settings.sync()
        self.status.set_label(f"Set {item['name']}" if ok else "The setting is locked and was not changed.")


def main():
    app = Adw.Application(application_id="name.zenova.Wallpapers")
    app.connect("activate", lambda a: (a.get_active_window() or Window(a)).present())
    return app.run(None)
