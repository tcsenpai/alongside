"""Bounded run of the real tray module (fake source). Quits itself after 5s; prints RSS and exit state."""
import os, subprocess, threading
import pystray
from commoncinema_agent import tray

orig = pystray.Icon.run
def run(self, setup=None):
    def s(icon):
        setup(icon); threading.Timer(5, icon.stop).start()
    return orig(self, setup=s)
pystray.Icon.run = run
threading.Timer(15, lambda: os._exit(99)).start() if False else None
w = threading.Timer(15, lambda: os._exit(99)); w.daemon = True; w.start()   # hard watchdog (daemon so it never keeps us alive)
tray.main()
rss = int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) / 1024
print(f"tray main() returned cleanly, rss={rss:.0f}MB")
