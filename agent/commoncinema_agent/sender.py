"""Forward Now Playing events to a CommonCinema server, with heartbeat and clean stop."""
import asyncio
import dataclasses
import logging

import httpx

from .config import Config
from .nowplaying import NowPlayingEvent, NowPlayingSource
from .privacy import payload, should_share

log = logging.getLogger("commoncinema.sender")
HEARTBEAT = 30.0   # server forgets a user after 90s without events


async def ensure_session(cfg: Config, client: httpx.AsyncClient) -> None:
    if cfg.token:
        return
    r = await client.post("/api/session", json={"nickname": cfg.nickname or "anon"})
    r.raise_for_status()
    cfg.token = r.json()["token"]
    cfg.save()


async def run(source: NowPlayingSource, cfg: Config, client: httpx.AsyncClient | None = None,
              heartbeat: float = HEARTBEAT, wake: asyncio.Event | None = None) -> None:
    """`wake` lets the UI force a re-evaluation right now (e.g. sharing toggled in the tray)."""
    own = client is None
    client = client or httpx.AsyncClient(base_url=cfg.server_url, timeout=10)
    last: NowPlayingEvent | None = None
    posted_live = False

    async def post(ev: NowPlayingEvent) -> None:
        nonlocal posted_live
        try:
            await ensure_session(cfg, client)
            r = await client.post("/api/nowplaying", json=payload(ev), headers={"Authorization": f"Bearer {cfg.token}"})
            if r.status_code == 401:     # server lost/rotated our session: start over next time
                cfg.token = ""
            r.raise_for_status()
            posted_live = ev.state != "stopped"
        except (httpx.HTTPError, OSError) as e:
            log.warning("send failed: %s", e)

    async def leave() -> None:
        nonlocal posted_live
        if posted_live and last:
            await post(dataclasses.replace(last, state="stopped"))
            posted_live = False

    it = source.events().__aiter__()
    nxt = asyncio.ensure_future(it.__anext__())
    wk: asyncio.Future | None = None
    try:
        while True:
            if wake and (wk is None or wk.done()):
                wk = asyncio.ensure_future(wake.wait())
            done, _ = await asyncio.wait({nxt, *([wk] if wk else [])}, timeout=heartbeat, return_when=asyncio.FIRST_COMPLETED)
            if nxt not in done:                    # heartbeat tick or UI wake: re-evaluate the last known event
                if wake:
                    wake.clear()                   # clear BEFORE reading cfg so a toggle during this pass is not lost
                if last and should_share(cfg, last):
                    await post(last)
                elif posted_live:
                    await leave()
                continue
            try:
                ev = nxt.result()
            except StopAsyncIteration:
                break
            nxt = asyncio.ensure_future(it.__anext__())
            last = ev
            if should_share(cfg, ev):
                await post(ev)
            elif posted_live:                      # sharing paused or app denied: disappear from the room
                await leave()
    finally:
        nxt.cancel()
        if wk:
            wk.cancel()
        await leave()
        if own:
            await client.aclose()
