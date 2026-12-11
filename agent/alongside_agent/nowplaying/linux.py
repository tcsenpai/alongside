"""Linux: MPRIS over the D-Bus session bus (dbus-next)."""
import asyncio
import itertools
import logging
from dataclasses import dataclass, field
from typing import AsyncIterator, Mapping

from .base import NowPlayingEvent, classify

log = logging.getLogger("alongside.linux")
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


@dataclass
class Player:
    app: str            # bus name without the MPRIS prefix: tells two instances/players apart
    meta: dict = field(default_factory=dict)
    status: str = "Stopped"
    position_us: int | None = None
    seq: int = 0        # bumped on every change: higher = changed more recently


def select_player(players: Mapping[str, Player]) -> str | None:
    """A playing player always wins, so a paused one cannot overwrite it; otherwise the most recently changed."""
    return max(players, key=lambda k: (players[k].status == "Playing", players[k].seq), default=None)


def next_event(players: Mapping[str, Player], last: NowPlayingEvent | None) -> NowPlayingEvent | None:
    """What to emit now: the selected player's event, a stop once the last player is gone, or nothing if unchanged."""
    key = select_player(players)
    if key is None:
        return NowPlayingEvent(title=None, source_app=last.source_app, state="stopped") if last and last.title else None
    p = players[key]
    ev = to_event(p.app, p.meta, p.status, p.position_us)
    return None if ev == last else ev


class LinuxSource:
    """UNVERIFIED on a real bus (developed on macOS): select_player/next_event are unit-tested, the D-Bus wiring is not."""

    async def events(self) -> AsyncIterator[NowPlayingEvent]:
        from dbus_next.aio import MessageBus  # lazy: only needed on Linux

        bus = await MessageBus().connect()
        q: asyncio.Queue[NowPlayingEvent] = asyncio.Queue()
        players: dict[str, Player] = {}
        props_of: dict[str, object] = {}
        seq, lock, tasks = itertools.count(1), asyncio.Lock(), set()
        last: NowPlayingEvent | None = None
        intro = await bus.introspect("org.freedesktop.DBus", "/org/freedesktop/DBus")
        dbus = bus.get_proxy_object("org.freedesktop.DBus", "/org/freedesktop/DBus", intro).get_interface("org.freedesktop.DBus")

        async def refresh() -> None:
            nonlocal last
            async with lock:
                key = select_player(players)
                if key:   # Position is not signalled while playing: read it fresh for whoever we are about to report
                    try:
                        players[key].position_us = (await props_of[key].call_get(PLAYER, "Position")).value
                    except Exception:   # optional property
                        players[key].position_us = None
                ev = next_event(players, last)
                if ev:
                    last = ev
                    q.put_nowait(ev)

        def spawn(coro) -> None:
            t = asyncio.ensure_future(coro)
            tasks.add(t)
            t.add_done_callback(tasks.discard)

        async def attach(name: str) -> None:
            if name in players:
                return
            try:
                obj = bus.get_proxy_object(name, "/org/mpris/MediaPlayer2", await bus.introspect(name, "/org/mpris/MediaPlayer2"))
                props = obj.get_interface("org.freedesktop.DBus.Properties")
                meta = _plain((await props.call_get(PLAYER, "Metadata")).value)
                status = (await props.call_get(PLAYER, "PlaybackStatus")).value
            except Exception as e:   # name appeared before it exported MPRIS, or exited meanwhile
                log.warning("cannot attach %s: %s", name, e)
                return
            p = players[name] = Player(name[len(PFX):], meta, status, seq=next(seq))
            props_of[name] = props

            def on_change(_iface, changed, _inv):
                if name not in players:
                    return
                if "Metadata" in changed:
                    p.meta = _plain(changed["Metadata"].value)
                if "PlaybackStatus" in changed:
                    p.status = changed["PlaybackStatus"].value
                if changed.keys() & {"Metadata", "PlaybackStatus"}:
                    p.seq = next(seq)
                    spawn(refresh())

            props.on_properties_changed(on_change)
            await refresh()

        def on_owner(name: str, old: str, new: str) -> None:
            if not name.startswith(PFX):
                return
            if new and not old:
                spawn(attach(name))
            elif old and not new and players.pop(name, None):   # the player exited: emit a stop or fall back to another
                props_of.pop(name, None)
                spawn(refresh())

        dbus.on_name_owner_changed(on_owner)   # subscribe first so players starting meanwhile are not missed
        for n in await dbus.call_list_names():
            if n.startswith(PFX):
                await attach(n)
        try:
            while True:
                yield await q.get()
        finally:
            for t in tasks:
                t.cancel()
            bus.disconnect()
