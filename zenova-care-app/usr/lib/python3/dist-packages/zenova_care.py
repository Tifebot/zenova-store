"""Zenova Care: system maintenance and diagnostics."""
import os,platform,shutil
from datetime import datetime
from pathlib import Path
import gi
gi.require_version("Gtk","4.0");gi.require_version("Adw","1")
from gi.repository import Adw,Gio,Gtk
def cache_dir():return Path(os.environ.get("XDG_CACHE_HOME",str(Path.home()/".cache"))).expanduser()
def folder_size(p):
 total=0
 if not p.exists():return total
 for root,dirs,files in os.walk(p,followlinks=False):
  dirs[:]=[d for d in dirs if not (Path(root)/d).is_symlink()]
  for f in files:
   q=Path(root)/f
   try:
    if not q.is_symlink():total+=q.stat().st_size
   except OSError:pass
 return total
def batteries():
 out=[]
 for p in sorted(Path("/sys/class/power_supply").glob("BAT*")):
  def read(k):
   try:return (p/k).read_text().strip()
   except OSError:return "Unavailable"
  health="Unavailable"
  try:
   full=int(read("energy_full"));design=int(read("energy_full_design"))
   if design:health=f"{min(100,round(full/design*100))}% of design capacity"
  except ValueError:pass
  out.append(f"{p.name}: {read('capacity')}% · {read('status')} · {health}")
 return out or ["No battery telemetry detected."]
def startup_files():return sorted((Path.home()/".config/autostart").glob("*.desktop"))
def entry_value(p,key,default=""):
 try:
  active=False
  for line in p.read_text(encoding="utf-8",errors="replace").splitlines():
   if line.strip()=="[Desktop Entry]":active=True
   elif line.startswith("[") and line.endswith("]"):active=False
   elif active and line.startswith(key+"="):return line.split("=",1)[1].strip()
 except OSError:pass
 return default
def set_enabled(p,enabled):
 lines=p.read_text(encoding="utf-8").splitlines();active=False;done=False;out=[]
 for line in lines:
  if line.strip()=="[Desktop Entry]":active=True
  elif line.startswith("[") and line.endswith("]"):active=False
  if active and line.startswith("Hidden="):
   if not done:out.append("Hidden="+("false" if enabled else "true"));done=True
   continue
  out.append(line)
 if not done:
  try:out.insert(out.index("[Desktop Entry]")+1,"Hidden="+("false" if enabled else "true"))
  except ValueError:raise ValueError("Invalid desktop entry")
 p.write_text("\n".join(out)+"\n",encoding="utf-8")
class Window(Adw.ApplicationWindow):
 def __init__(self,app):
  super().__init__(application=app,title="Zenova Care");self.set_default_size(820,680);self.set_size_request(620,480)
  shell=Adw.ToolbarView();bar=Adw.HeaderBar();bar.set_title_widget(Gtk.Label(label="Zenova Care"));shell.add_top_bar(bar);self.set_content(shell)
  page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12);page.set_margin_top(20);page.set_margin_bottom(20);page.set_margin_start(24);page.set_margin_end(24);shell.set_content(page)
  t=Gtk.Label(label="Keep your system healthy",xalign=0);t.add_css_class("title-1");page.append(t)
  t=Gtk.Label(label="Storage cleanup, battery information, startup controls and exportable diagnostics.",xalign=0,wrap=True);t.add_css_class("dim-label");page.append(t)
  self.storage=Gtk.Label(xalign=0,wrap=True);self.storage.add_css_class("card");page.append(self.storage)
  row=Gtk.Box(spacing=8);b=Gtk.Button(label="Refresh storage");b.connect("clicked",lambda *_:self.refresh());row.append(b)
  b=Gtk.Button(label="Clean user cache");b.add_css_class("suggested-action");b.connect("clicked",self.confirm_clean);row.append(b);page.append(row)
  t=Gtk.Label(label="Battery",xalign=0);t.add_css_class("title-3");page.append(t);self.battery=Gtk.Label(xalign=0,wrap=True);page.append(self.battery)
  t=Gtk.Label(label="Startup applications",xalign=0);t.add_css_class("title-3");page.append(t)
  self.starts=Gtk.ListBox();self.starts.add_css_class("boxed-list");sc=Gtk.ScrolledWindow();sc.set_min_content_height(110);sc.set_max_content_height(180);sc.set_child(self.starts);page.append(sc)
  row=Gtk.Box(spacing=8);b=Gtk.Button(label="Export system report");b.add_css_class("suggested-action");b.connect("clicked",self.export);row.append(b)
  b=Gtk.Button(label="Refresh all");b.connect("clicked",lambda *_:self.refresh());row.append(b);page.append(row)
  self.status=Gtk.Label(label="Cleanup only affects your own cache folder. System files and personal documents are not removed.",xalign=0,wrap=True);self.status.add_css_class("dim-label");page.append(self.status);self.refresh()
 def refresh(self):
  u=shutil.disk_usage(Path.home());self.storage.set_text(f"Home disk: {u.free/1024**3:.1f} GB free of {u.total/1024**3:.1f} GB\nUser cache: {folder_size(cache_dir())/1024**2:.0f} MB")
  self.battery.set_text("\n".join(batteries()))
  while row:=self.starts.get_first_child():self.starts.remove(row)
  items=startup_files()
  for p in items:
   c=Gtk.CheckButton(label=entry_value(p,"Name",p.stem));c.set_active(entry_value(p,"Hidden","false").lower()!="true");c.set_tooltip_text(str(p));c.connect("toggled",self.toggle,p)
   row=Gtk.ListBoxRow();row.set_child(c);self.starts.append(row)
  if not items:
   row=Gtk.ListBoxRow();l=Gtk.Label(label="No per-user startup apps found.");l.add_css_class("dim-label");row.set_child(l);self.starts.append(row)
 def toggle(self,b,p):
  try:set_enabled(p,b.get_active());self.status.set_text(f"Updated {p.name}.")
  except (OSError,ValueError) as e:self.status.set_text(str(e));b.set_active(not b.get_active())
 def confirm_clean(self,*_):
  p=cache_dir();d=Adw.MessageDialog(transient_for=self,heading="Clean your user cache?",body=f"Remove contents of {p}? About {folder_size(p)/1024**2:.0f} MB is stored there. Only your own cache is affected.")
  d.add_response("cancel","Cancel");d.add_response("clean","Clean cache");d.set_response_appearance("clean",Adw.ResponseAppearance.DESTRUCTIVE);d.connect("response",self.clean,p);d.present()
 def clean(self,d,r,p):
  d.close()
  if r!="clean":return
  count=0
  try:
   p.mkdir(parents=True,exist_ok=True)
   for q in p.iterdir():
    try:
     if q.is_symlink() or q.is_file():q.unlink()
     elif q.is_dir():shutil.rmtree(q)
     count+=1
    except OSError:pass
   self.status.set_text(f"Removed {count} cache items.")
  except OSError as e:self.status.set_text(f"Cleanup failed: {e}")
  self.refresh()
 def report(self):
  u=shutil.disk_usage(Path.home())
  try:release=Path("/etc/os-release").read_text()
  except OSError:release="Unavailable"
  try:memory=next((x.split(":",1)[1].strip() for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemTotal:")),"Unavailable")
  except OSError:memory="Unavailable"
  starts=[f"{entry_value(p,'Name',p.stem)}: {'disabled' if entry_value(p,'Hidden','false').lower()=='true' else 'enabled'}" for p in startup_files()]
  return "\n".join(["ZENOVA CARE SYSTEM REPORT",datetime.now().astimezone().isoformat(),"",release,f"Kernel: {platform.release()}",f"Architecture: {platform.machine()}",f"Memory: {memory}",f"Home disk free: {u.free}/{u.total} bytes",f"User cache: {folder_size(cache_dir())} bytes","","BATTERY",*batteries(),"","STARTUP APPS",*(starts or ["None found"]),"","Review this report before sharing; it may include your hostname and application names."])
 def export(self,*_):
  d=Gtk.FileChooserNative.new("Export system report",self,Gtk.FileChooserAction.SAVE,"Save","Cancel");d.set_current_name("zenova-system-report.txt");d.connect("response",self.exported);d.show()
 def exported(self,d,r):
  if r==Gtk.ResponseType.ACCEPT:
   f=d.get_file()
   try:
    if f and f.get_path():Path(f.get_path()).write_text(self.report(),encoding="utf-8");self.status.set_text("System report exported.")
   except OSError as e:self.status.set_text(f"Export failed: {e}")
  d.destroy()
class App(Adw.Application):
 def __init__(self):super().__init__(application_id="name.zenova.Care",flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
 def do_activate(self):w=self.props.active_window or Window(self);w.present()
def main():return App().run(None)
if __name__=="__main__":raise SystemExit(main())
