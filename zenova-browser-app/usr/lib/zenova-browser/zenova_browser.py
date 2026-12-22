"""Zenova Browser — Safari-inspired GTK4 and WebKitGTK browser."""
from __future__ import annotations
import json
import re
from pathlib import Path
from urllib.parse import quote, urlparse
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Adw, Gio, Gtk, WebKit

APP_ID = "name.zenova.Browser"
DATA_DIR = Path.home() / ".local/share/zenova-browser"

def normalise_address(value: str) -> str:
    value = value.strip()
    if not value:
        return "https://duckduckgo.com/"
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        parsed = urlparse(value)
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            return value
        return "https://duckduckgo.com/?q=" + quote(value)
    if " " in value or "." not in value:
        return "https://duckduckgo.com/?q=" + quote(value)
    return "https://" + value

def read_json(name: str, fallback):
    try:
        value = json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
        return value if isinstance(value, list) else fallback
    except (OSError, ValueError):
        return fallback

def write_json(name: str, value):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    target = DATA_DIR / name
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(value[-500:], indent=2), encoding="utf-8")
    temporary.replace(target)

class BrowserWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Zenova Browser", default_width=1200, default_height=780)
        self.history = read_json("history.json", [])
        self.bookmarks = read_json("bookmarks.json", [])
        self.private = False
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        header = Adw.HeaderBar()
        self.back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back")
        self.forward = Gtk.Button(icon_name="go-next-symbolic", tooltip_text="Forward")
        self.reload = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Reload")
        self.home = Gtk.Button(icon_name="go-home-symbolic", tooltip_text="Home")
        for button in (self.back, self.forward, self.reload, self.home):
            header.pack_start(button)
        self.address = Gtk.Entry(hexpand=True, placeholder_text="Search or enter website address")
        self.address.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "security-high-symbolic")
        header.set_title_widget(self.address)
        self.bookmark = Gtk.Button(icon_name="bookmark-new-symbolic", tooltip_text="Bookmark this page")
        self.bookmarks_button = Gtk.Button(label="Bookmarks")
        self.history_button = Gtk.Button(label="History")
        self.private_button = Gtk.ToggleButton(label="Private")
        self.new_tab_button = Gtk.Button(icon_name="tab-new-symbolic", tooltip_text="New tab")
        header.pack_end(self.bookmark)
        header.pack_end(self.bookmarks_button)
        header.pack_end(self.history_button)
        header.pack_end(self.private_button)
        header.pack_end(self.new_tab_button)
        root.append(header)
        self.tabs = Gtk.Notebook(scrollable=True, hexpand=True, vexpand=True)
        root.append(self.tabs)
        self.status = Gtk.Label(label="Ready", xalign=0, margin_start=12, margin_top=4, margin_bottom=4, css_classes=["dim-label"])
        root.append(self.status)
        self.set_content(root)
        self.back.connect("clicked", lambda *_: self.active_view() and self.active_view().go_back())
        self.forward.connect("clicked", lambda *_: self.active_view() and self.active_view().go_forward())
        self.reload.connect("clicked", lambda *_: self.active_view() and self.active_view().reload())
        self.home.connect("clicked", lambda *_: self.navigate("https://duckduckgo.com/"))
        self.address.connect("activate", lambda entry: self.navigate(normalise_address(entry.get_text())))
        self.bookmark.connect("clicked", self.add_bookmark)
        self.bookmarks_button.connect("clicked", lambda *_: self.show_saved(self.bookmarks, "Bookmarks"))
        self.history_button.connect("clicked", lambda *_: self.show_saved(self.history, "History"))
        self.new_tab_button.connect("clicked", lambda *_: self.new_tab())
        self.private_button.connect("toggled", self.toggle_private)
        self.new_tab()

    def active_view(self):
        page = self.tabs.get_nth_page(self.tabs.get_current_page())
        return page if page else None

    def new_tab(self, uri="https://duckduckgo.com/", private=None):
        private = self.private if private is None else private
        context = WebKit.WebContext.new_ephemeral() if private else WebKit.WebContext.get_default()
        view = WebKit.WebView.new_with_context(context)
        view.set_hexpand(True)
        view.set_vexpand(True)
        view.connect("load-changed", self.load_changed)
        view.connect("load-failed", self.load_failed)
        view.connect("download-started", self.download_started)
        view.is_private = private
        label = Gtk.Label(label="Private tab" if private else "New tab")
        tab = Gtk.Box(spacing=4)
        tab.append(label)
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Close tab")
        close.set_has_frame(False)
        close.connect("clicked", lambda _button, current=view: self.close_tab(current))
        tab.append(close)
        page = self.tabs.append_page(view, tab)
        self.tabs.set_tab_reorderable(view, True)
        self.tabs.set_current_page(page)
        view.load_uri(uri)
        return view

    def close_tab(self, view):
        page = self.tabs.page_num(view)
        if page >= 0:
            self.tabs.remove_page(page)
        if self.tabs.get_n_pages() == 0:
            self.new_tab()

    def navigate(self, uri):
        view = self.active_view()
        if view:
            view.load_uri(normalise_address(uri))

    def show_saved(self, items, heading):
        window = Gtk.Window(title=heading, transient_for=self, modal=True,
                            default_width=520, default_height=440)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                      margin_start=14, margin_end=14, margin_top=14, margin_bottom=14)
        box.append(Gtk.Label(label=heading, xalign=0, css_classes=["title-2"]))
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, show_separators=True)
        for item in reversed(items[-100:]):
            uri = item.get("uri", "")
            if not uri:
                continue
            button = Gtk.Button(label=item.get("title") or uri, halign=Gtk.Align.FILL)
            button.connect("clicked", lambda _button, address=uri: (self.navigate(address), window.close()))
            listing.append(button)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(listing)
        box.append(scroll)
        close = Gtk.Button(label="Close", halign=Gtk.Align.END)
        close.connect("clicked", lambda *_: window.close())
        box.append(close)
        window.set_child(box)
        window.present()

    def load_changed(self, view, event):
        uri = view.get_uri() or ""
        if event == WebKit.LoadEvent.COMMITTED:
            if self.tabs.get_current_page() >= 0:
                self.address.set_text(uri)
            if uri.startswith(("http://", "https://")) and not getattr(view, "is_private", False):
                self.history.append({"title": view.get_title() or uri, "uri": uri})
                write_json("history.json", self.history)
        elif event == WebKit.LoadEvent.FINISHED:
            title = view.get_title() or "Zenova Browser"
            index = self.tabs.page_num(view)
            tab_label = self.tabs.get_tab_label(view)
            if isinstance(tab_label, Gtk.Box):
                label = tab_label.get_first_child()
                if isinstance(label, Gtk.Label):
                    label.set_text(title[:24])
            self.status.set_text(uri)

    def load_failed(self, _view, _event, uri, error):
        self.status.set_text(f"Could not load {uri}: {error.message}")
        return False

    def add_bookmark(self, *_):
        view = self.active_view()
        if not view or not view.get_uri():
            return
        if getattr(view, "is_private", False):
            self.status.set_text("Bookmarks are disabled in private tabs.")
            return
        item = {"title": view.get_title() or view.get_uri(), "uri": view.get_uri()}
        if item not in self.bookmarks:
            self.bookmarks.append(item)
            write_json("bookmarks.json", self.bookmarks)
            self.status.set_text("Bookmark saved.")

    def toggle_private(self, button):
        enabled = button.get_active()
        self.private = enabled
        self.status.set_text("Private mode: history and bookmarks are not saved for private tabs." if enabled else "Private mode off.")
        self.new_tab(private=enabled)

    def download_started(self, _view, download):
        downloads = Path.home() / "Downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        download.connect("decide-destination", self.choose_download_destination)
        self.status.set_text("Download started.")

    def choose_download_destination(self, download, suggested):
        downloads = Path.home() / "Downloads"
        name = Path(suggested).name or "download"
        target = downloads / name
        stem, suffix, number = target.stem, target.suffix, 1
        while target.exists():
            target = downloads / f"{stem} ({number}){suffix}"
            number += 1
        download.set_destination(target.as_uri())
        return True

def main():
    app = Adw.Application(application_id="name.zenova.Browser")
    app.connect("activate", lambda a: (a.get_active_window() or BrowserWindow(a)).present())
    return app.run(None)

if __name__ == "__main__":
    raise SystemExit(main())
