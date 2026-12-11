"""Linux: MPRIS over the D-Bus session bus (dbus-next)."""
import asyncio
from typing import AsyncIterator

from .base import NowPlayingEvent, classify

PFX = "org.mpris.MediaPlayer2."
PLAYER = "org.mpris.MediaPlayer2.Player"
_STATE = {"Playing": "playing", "Paused": "paused", "Stopped": "stopped"}


def to_event(app: str, meta: dict, status: str, position_us: int | None = None) -> NowPlayingEvent:
    """`meta`/`status` are plain Python values (already unwrapped from dbus Variants)."""
    artist = meta.get("xesam:artist")
    artist = artist[0] if isinstance(artist, list) and artist else (artist or None)
    length = meta.get("mpris:length")
    return NowPlayingEvent(
        title=meta.get("xesam:title") or None,
        artist=artist,
        album=meta.get("xesam:album") or None,
        source_app=app,
        kind=classify(app, artist),
        duration_sec=length / 1e6 if length else None,
        position_sec=position_us / 1e6 if position_us is not None else None,
        state=_STATE.get(status, "stopped"),
        url=meta.get("xesam:url") or None,
    )


def _plain(d: dict) -> dict:
    return {k: v.value for k, v in d.items()}


class LinuxSource:
    async def events(self) -> AsyncIterator[NowPlayingEvent]:
        from dbus_next.aio import MessageBus  # lazy: only needed on Linux

        bus = await MessageBus().connect()
        q: asyncio.Queue[NowPlayingEvent] = asyncio.Queue()
        intro = await bus.introspect("org.freedesktop.DBus", "/org/freedesktop/DBus")
        dbus = bus.get_proxy_object("org.freedesktop.DBus", "/org/freedesktop/DBus", intro).get_interface("org.freedesktop.DBus")

        async def attach(name: str) -> None:
            app = name[len(PFX):]
            obj = bus.get_proxy_object(name, "/org/mpris/MediaPlayer2", await bus.introspect(name, "/org/mpris/MediaPlayer2"))
            props = obj.get_interface("org.freedesktop.DBus.Properties")
            meta = _plain((await props.call_get(PLAYER, "Metadata")).value)
            status = (await props.call_get(PLAYER, "PlaybackStatus")).value
            state = {"meta": meta, "status": status}
            await q.put(to_event(app, meta, status))

            def on_change(_iface, changed, _inv):
                if "Metadata" in changed:
                    state["meta"] = _plain(changed["Metadata"].value)
                if "PlaybackStatus" in changed:
                    state["status"] = changed["PlaybackStatus"].value
                if changed.keys() & {"Metadata", "PlaybackStatus"}:
                    q.put_nowait(to_event(app, state["meta"], state["status"]))

            props.on_properties_changed(on_change)

        for n in await dbus.call_list_names():
            if n.startswith(PFX):
                await attach(n)
        try:
            while True:
                yield await q.get()
        finally:
            bus.disconnect()
