"""Tray app: pystray on the MAIN thread, the asyncio sender in a daemon thread. Sharing is OFF until the user turns it on."""
import asyncio
import logging
import threading
import webbrowser

import pystray
from PIL import Image, ImageDraw

from . import i18n
from .config import Config
from .nowplaying import detect
from .sender import run

log = logging.getLogger("commoncinema.tray")
_ICONS: dict[bool, Image.Image] = {}


def icon_image(on: bool) -> Image.Image:
    if on not in _ICONS:   # cached: no new image per toggle
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((8, 8, 56, 56), fill=(245, 158, 11, 255) if on else (140, 140, 140, 255))
        _ICONS[on] = im
    return _ICONS[on]


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    cfg, s = Config.load(), i18n.load()
    loop = asyncio.new_event_loop()
    wake = asyncio.Event()

    def toggle(icon: pystray.Icon, _item) -> None:
        cfg.sharing = not cfg.sharing
        if cfg.sharing and not cfg.consented:      # the explicit act of switching it on is the consent
            cfg.consented = True
            icon.notify(i18n.t(s, "consent", server=cfg.server_url))
        cfg.save()
        icon.icon = icon_image(cfg.sharing)
        icon.title = s["on"] if cfg.sharing else s["off"]
        loop.call_soon_threadsafe(wake.set)

    def runner() -> None:
        asyncio.set_event_loop(loop)
        wake_ev = wake
        try:
            loop.run_until_complete(run(detect(), cfg, wake=wake_ev))
        except Exception:   # surface source errors (e.g. adapter missing) instead of dying silently
            log.exception("now-playing source stopped")

    menu = pystray.Menu(
        pystray.MenuItem(lambda _i: s["share"], toggle, checked=lambda _i: cfg.sharing),
        pystray.MenuItem(s["open"], lambda _i, _m: webbrowser.open(cfg.server_url)),
        pystray.MenuItem(s["quit"], lambda icon, _m: icon.stop()),
    )
    icon = pystray.Icon("commoncinema", icon_image(cfg.sharing), s["on"] if cfg.sharing else s["off"], menu)

    def setup(icon: pystray.Icon) -> None:
        icon.visible = True
        threading.Thread(target=runner, daemon=True, name="sender").start()

    icon.run(setup=setup)       # blocks until Quit
    loop.call_soon_threadsafe(loop.stop)


if __name__ == "__main__":
    main()
