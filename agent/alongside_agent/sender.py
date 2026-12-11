"""Forward Now Playing events to a Alongside server, with heartbeat and clean stop."""
import asyncio
import dataclasses
import logging
import threading
import time

import httpx

from .config import Config, check_server_url
from .nowplaying import NowPlayingEvent, NowPlayingSource
from .privacy import payload, should_share

log = logging.getLogger("alongside.sender")
HEARTBEAT = 30.0   # server forgets a user after 90s without events
MIN_GAP = 15.0     # same-track ticks go out at most 4 a minute: the server allows 6, and track changes need the headroom
STOP_TRIES, STOP_BACKOFF = 3, 0.5


def now_ms() -> int:
    return time.time_ns() // 1_000_000


async def ensure_session(cfg: Config, client: httpx.AsyncClient) -> None:
    base = str(client.base_url)
    if cfg.token_for(base):
        return
    r = await client.post("/api/session", json={"nickname": cfg.nickname or "anon"})
    r.raise_for_status()
    cfg.set_token(base, r.json()["token"])
    cfg.save()


def request_stop(loop: asyncio.AbstractEventLoop, stop: asyncio.Event, done: threading.Event, timeout: float = 3.0) -> bool:
    """Ask run() to leave and clean up, from another thread; True if it finished within `timeout`."""
    loop.call_soon_threadsafe(stop.set)
    return done.wait(timeout)


async def run(source: NowPlayingSource, cfg: Config, client: httpx.AsyncClient | None = None,
              heartbeat: float = HEARTBEAT, wake: asyncio.Event | None = None, stop: asyncio.Event | None = None, min_gap: float = MIN_GAP) -> None:
    """`wake` lets the UI force a re-evaluation right now (e.g. sharing toggled in the tray); `stop` ends the run cleanly."""
    check_server_url(str(client.base_url) if client else cfg.server_url, cfg.allow_insecure)
    own = client is None
    client = client or httpx.AsyncClient(base_url=cfg.server_url, timeout=10)
    base = str(client.base_url)
    last: NowPlayingEvent | None = None      # last event observed (shared or not)
    seen_at = 0.0                            # monotonic time `last` was observed
    last_posted: NowPlayingEvent | None = None   # last event we actually sent: the only source of a stop payload
    posted_live = False
    posted_key: tuple | None = None   # identity (title, app, state...) of the last event the server accepted
    posted_at = float('-inf')         # monotonic time of the last attempt
    dirty = False                     # a same-track event was skipped: send the freshest one once min_gap has passed

    def key(e: NowPlayingEvent) -> tuple:
        return (e.title, e.artist, e.album, e.source_app, e.kind, e.state)

    def current() -> NowPlayingEvent:
        """`last` as of now: position keeps moving only while playing, ts is always fresh."""
        assert last
        pos = last.position_sec
        if last.state == "playing" and pos is not None:
            pos += time.monotonic() - seen_at
            if last.duration_sec:
                pos = min(pos, last.duration_sec)
        return dataclasses.replace(last, position_sec=pos, ts=now_ms())

    async def post(ev: NowPlayingEvent) -> bool:
        nonlocal posted_live, last_posted, posted_key, posted_at, dirty
        posted_at, dirty = time.monotonic(), False
        if ev.state != "stopped":
            last_posted = ev
        try:
            await ensure_session(cfg, client)
            r = await client.post("/api/nowplaying", json=payload(ev), headers={"Authorization": f"Bearer {cfg.token_for(base)}"})
            if r.status_code == 401:     # server lost/rotated our session: start over next time
                cfg.set_token(base, "")
            r.raise_for_status()
            posted_live = ev.state != "stopped"
            posted_key = key(ev)
            return True
        except (httpx.HTTPError, OSError) as e:
            log.warning("send failed: %s", e)
            return False

    async def leave() -> None:
        if not (posted_live and last_posted):
            return
        for i in range(STOP_TRIES):      # still "live" until the server confirms: a later pass retries
            if await post(dataclasses.replace(last_posted, state="stopped", ts=now_ms())):
                return
            if i < STOP_TRIES - 1:
                await asyncio.sleep(STOP_BACKOFF)

    it = source.events().__aiter__()
    nxt = asyncio.ensure_future(it.__anext__())
    wk = sk = None
    try:
        while True:
            if wake and (wk is None or wk.done()):
                wk = asyncio.ensure_future(wake.wait())
            if stop and sk is None:
                sk = asyncio.ensure_future(stop.wait())
            due = posted_at + (min_gap if dirty else heartbeat)   # measured from the last post, so a steady stream of events cannot starve the heartbeat
            done, _ = await asyncio.wait({nxt, *(f for f in (wk, sk) if f)}, timeout=max(0.0, due - time.monotonic()) if posted_at != float('-inf') else heartbeat,
                                         return_when=asyncio.FIRST_COMPLETED)
            if sk in done:
                break
            if nxt not in done:                    # heartbeat tick or UI wake: re-evaluate the last known event
                if wake:
                    wake.clear()                   # clear BEFORE reading cfg so a toggle during this pass is not lost
                if last and should_share(cfg, last):
                    await post(current())
                elif posted_live:
                    await leave()
                continue
            try:
                ev = nxt.result()
            except StopAsyncIteration:
                break
            nxt = asyncio.ensure_future(it.__anext__())
            last, seen_at = ev, time.monotonic()
            if should_share(cfg, ev):
                if key(ev) != posted_key or time.monotonic() - posted_at >= min_gap:   # new track/state now; same track only every min_gap
                    await post(current())
                else:
                    dirty = True
            elif posted_live:                      # sharing paused or app denied: disappear from the room
                await leave()
    finally:
        pending = [f for f in (nxt, wk, sk) if f]
        for f in pending:
            f.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        aclose = getattr(it, "aclose", None)
        if aclose:
            await aclose()                         # runs the source's cleanup (e.g. kills the adapter child) before we return
        await leave()
        if own:
            await client.aclose()
