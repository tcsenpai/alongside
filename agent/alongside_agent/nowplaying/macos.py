"""macOS: read Now Playing through ungive/mediaremote-adapter run under /usr/bin/perl.

Direct MediaRemote calls return nothing on recent macOS (verified on 27.2); the system perl is
entitled, so the adapter loads the framework inside it and streams JSON lines.
"""
import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from .base import NowPlayingEvent, classify

log = logging.getLogger("alongside.macos")
_sleep = asyncio.sleep   # indirection so tests can run the backoff without waiting
BACKOFF_MIN, BACKOFF_MAX = 1.0, 30.0
PERL = "/usr/bin/perl"
ADAPTER_DIR = Path.home() / "Library" / "Application Support" / "alongside" / "mediaremote-adapter"


def _position(p: dict, now: datetime) -> float | None:
    """elapsedTime is as of `timestamp`; advance it by the playback rate."""
    el = p.get("elapsedTime")
    if el is None:
        return None
    try:
        ts = datetime.fromisoformat(str(p["timestamp"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return el
    return max(0.0, el + float(p.get("playbackRate") or 0) * (now - ts).total_seconds())


def to_event(p: dict, now: datetime | None = None) -> NowPlayingEvent | None:
    if not p or not (p.get("title") or p.get("bundleIdentifier")):
        return None
    app = p.get("bundleIdentifier") or ""
    artist = p.get("artist") or None
    return NowPlayingEvent(
        title=p.get("title") or None, artist=artist, album=p.get("album") or None, source_app=app,
        kind=classify(app, artist), duration_sec=p.get("duration"),
        position_sec=_position(p, now or datetime.now(timezone.utc)),
        state="playing" if p.get("playing") else "paused",
    )


class StreamState:
    """The adapter sends full payloads (`diff:false`) and partial ones (`diff:true`, null = key removed)."""

    def __init__(self) -> None:
        self.state: dict = {}
        self._had_title = False
        self._app = ""

    def feed(self, line: str, now: datetime | None = None) -> NowPlayingEvent | None:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict):
            return None
        payload = obj.get("payload") if "payload" in obj else obj
        if not isinstance(payload, dict):
            return None
        if obj.get("diff"):
            for k, v in payload.items():
                if v is None:
                    self.state.pop(k, None)
                else:
                    self.state[k] = v
        else:
            self.state = dict(payload)
        ev = to_event(self.state, now)
        if ev and ev.title:
            self._had_title, self._app = True, ev.source_app
            return ev
        if self._had_title:      # the player was cleared: must reach the sender as a stop, not vanish
            self._had_title = False
            return NowPlayingEvent(title=None, source_app=self._app, state="stopped")
        return ev


def parse_adapter_line(line: str) -> NowPlayingEvent | None:
    """Stateless convenience for a single full line."""
    return StreamState().feed(line)


class MacOSSource:
    def __init__(self, script: str | None = None, framework: str | None = None):
        self._script = script or os.environ.get("CC_MR_ADAPTER_SCRIPT") or str(ADAPTER_DIR / "mediaremote-adapter.pl")
        self._framework = framework or os.environ.get("CC_MR_ADAPTER_FRAMEWORK") or str(ADAPTER_DIR / "MediaRemoteAdapter.framework")
        if not (Path(self._script).is_file() and Path(self._framework).is_dir()):
            raise RuntimeError("mediaremote-adapter not found: run agent/scripts/build-mediaremote-adapter.sh "
                               "(or set CC_MR_ADAPTER_SCRIPT and CC_MR_ADAPTER_FRAMEWORK)")

    async def events(self) -> AsyncIterator[NowPlayingEvent]:
        """Never ends on its own: a dead adapter yields a stop, then is restarted with backoff."""
        delay = BACKOFF_MIN
        while True:
            got = False
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    PERL, self._script, self._framework, "stream",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )
                assert proc.stdout
                state = StreamState()
                async for raw in proc.stdout:
                    ev = state.feed(raw.decode("utf-8", "replace"))
                    if ev:
                        got, delay = True, BACKOFF_MIN
                        yield ev
            except OSError as e:
                log.warning("cannot start adapter: %s", e)
            finally:  # never leave the child behind
                if proc and proc.returncode is None:
                    proc.kill()
                if proc:
                    await proc.wait()
            log.warning("adapter exited, restarting in %.0fs", delay)
            if got:
                yield NowPlayingEvent(title=None, source_app="", state="stopped")
            await _sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX)
