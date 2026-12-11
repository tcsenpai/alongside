"""Spike: pystray tray on macOS, bounded run, RSS sampled, clean shutdown. Safe: hard watchdog."""
import os, subprocess, threading, time
from PIL import Image, ImageDraw
import pystray

DUR = float(os.environ.get('DUR', 8)); STEP = float(os.environ.get('STEP', 1)); HARD_LIMIT = DUR + 8  # watchdog: kill the process no matter what
_w = threading.Timer(HARD_LIMIT, lambda: os._exit(99)); _w.daemon = True; _w.start()

def rss_mb():
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())]).strip()) / 1024

_IMGS = {}
def img(on):
    if on in _IMGS: return _IMGS[on]
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.ellipse((8, 8, 56, 56), fill=(40, 200, 90, 255) if on else (150, 150, 150, 255)); _IMGS[on] = im; return im

state = {"sharing": True, "events": 0}
def toggle(icon, item):
    state["sharing"] = not state["sharing"]; icon.icon = img(state["sharing"])
menu = pystray.Menu(pystray.MenuItem("Share what I watch", toggle, checked=lambda i: state["sharing"]),
                    pystray.MenuItem("Quit", lambda icon, item: icon.stop()))
icon = pystray.Icon("cc-spike", img(True), "CommonCinema spike", menu)
samples = []

def worker(icon):
    icon.visible = True
    t0 = time.time(); samples.append(rss_mb())
    while time.time() - t0 < DUR:
        state["events"] += 1                       # stands in for incoming Now Playing events
        if state["events"] % int(os.environ.get('EVERY', 3)) == 0: toggle(icon, None)
        samples.append(rss_mb()); time.sleep(STEP)
    icon.visible = False; icon.stop()

icon.run(setup=lambda i: threading.Thread(target=worker, args=(i,), daemon=True).start())
print(f"tray stopped cleanly. events={state['events']} rss_start={samples[0]:.0f}MB rss_end={samples[-1]:.0f}MB max={max(samples):.0f}MB")
