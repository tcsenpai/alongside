"""Tray app: pystray on the MAIN thread, the asyncio sender in a daemon thread. Sharing is OFF until the user turns it on."""
import asyncio
import logging
import os
import sys
import threading
import webbrowser
from types import SimpleNamespace

import httpx
from PIL import Image, ImageDraw

from . import i18n
from .config import Config
from .nowplaying import detect
from .sender import request_stop, run
from .settings import SettingsServer, actions_for

log = logging.getLogger("alongside.tray")
_ICONS: dict[bool, Image.Image] = {}


def icon_image(on: bool) -> Image.Image:
    if on not in _ICONS:   # cached: no new image per toggle
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((8, 8, 56, 56), fill=(245, 158, 11, 255) if on else (140, 140, 140, 255))
        _ICONS[on] = im
    return _ICONS[on]


def web_url(cfg: Config) -> str:
    """Where "Open Alongside" goes. The session token rides in the URL fragment (never sent to the server or logged by it) so the
    browser becomes the same user as this agent: that is what lets the web offer to follow your track and stamp your messages."""
    token = cfg.token_for(cfg.server_url)
    return f"{cfg.server_url.rstrip('/')}/#t={token}" if token else cfg.server_url


def startup_notice(cfg: Config, s: dict) -> str | None:
    """Persisted consent resumes sharing on launch: say so out loud instead of silently."""
    return s["on"] if cfg.sharing else None


def notify(icon, msg: str) -> None:
    """pystray's macOS backend crashes without a title, and a failed notification must never kill the tray."""
    try:
        icon.notify(msg, "Alongside")
    except Exception:
        log.exception("notification failed")


def main() -> None:
    import pystray   # lazy: on headless Linux this import opens an X display and fails, which must not break importing this module (tests, CI)
    logging.basicConfig(level=logging.INFO)
    cfg, s = Config.load(), i18n.load()
    loop = asyncio.new_event_loop()
    wake, stop, done = asyncio.Event(), asyncio.Event(), threading.Event()
    h = SimpleNamespace(quitting=False)

    def toggle(icon, _item) -> None:
        cfg.sharing = not cfg.sharing
        if cfg.sharing and not cfg.consented:      # the explicit act of switching it on is the consent
            cfg.consented = True
            notify(icon, i18n.t(s, "consent", server=cfg.server_url))
        cfg.save()
        icon.icon = icon_image(cfg.sharing)
        icon.title = s["on"] if cfg.sharing else s["off"]
        loop.call_soon_threadsafe(wake.set)

    def runner(icon) -> None:
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run(detect(), cfg, wake=wake, stop=stop))
        except Exception:   # surface source errors (e.g. adapter missing) instead of dying silently
            log.exception("now-playing source stopped")
        finally:
            done.set()
        if not h.quitting:   # source gone for good: don't keep claiming we are sharing
            cfg.sharing = False
            cfg.save()
            icon.icon, icon.title = icon_image(False), s["off"]

    def rename_remote() -> None:
        token = cfg.token_for(cfg.server_url)
        if not token:          # no session yet: the nickname is used when one is created
            return
        try:
            httpx.patch(f"{cfg.server_url.rstrip('/')}/api/me", json={"nickname": cfg.nickname}, headers={"Authorization": f"Bearer {token}"}, timeout=10).raise_for_status()
        except httpx.HTTPError:
            log.warning("could not rename on the server", exc_info=True)

    def restart() -> None:
        """New server: leave the old one cleanly, then replace this process. Consent was given for the old server, so sharing starts off."""
        h.quitting = True
        cfg.sharing, cfg.consented = False, False
        cfg.save()
        request_stop(loop, stop, done)
        os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])

    def saved(diff: set[str]) -> None:
        todo = actions_for(diff)
        if "wake" in todo:
            loop.call_soon_threadsafe(wake.set)
        if "rename" in todo:
            threading.Thread(target=rename_remote, daemon=True, name="rename").start()
        if "restart" in todo:
            threading.Timer(0.5, restart).start()     # after the page confirming the save has been sent

    settings = SettingsServer(cfg, s, saved)

    def quit_(icon, _item) -> None:
        h.quitting = True
        if not request_stop(loop, stop, done):   # leave + child cleanup BEFORE the loop dies
            log.warning("sender did not stop within 3s")
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(lambda _i: s["share"], toggle, checked=lambda _i: cfg.sharing),
        pystray.MenuItem(s["open"], lambda _i, _m: webbrowser.open(web_url(cfg))),
        pystray.MenuItem(s["settings"], lambda _i, _m: webbrowser.open(settings.url())),
        pystray.MenuItem(s["quit"], quit_),
    )
    icon = pystray.Icon("alongside", icon_image(cfg.sharing), s["on"] if cfg.sharing else s["off"], menu)

    def setup(icon) -> None:
        icon.visible = True
        threading.Thread(target=runner, args=(icon,), daemon=True, name="sender").start()
        if msg := startup_notice(cfg, s):
            notify(icon, msg)

    icon.run(setup=setup)       # blocks until Quit
    request_stop(loop, stop, done)    # icon.stop() from anywhere else (signal, setup error) still leaves cleanly


if __name__ == "__main__":
    main()
