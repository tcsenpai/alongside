"""macOS: read Now Playing through ungive/mediaremote-adapter run under /usr/bin/perl.

Direct MediaRemote calls return nothing on recent macOS (verified on 27.2); the system perl is
entitled, so the adapter loads the framework inside it and streams JSON lines.
"""
import asyncio
import json
import os
from typing import AsyncIterator

from .base import NowPlayingEvent, classify

PERL = "/usr/bin/perl"


def parse_adapter_line(line: str) -> NowPlayingEvent | None:
    """One `stream` line -> event. Returns None for lines without a payload."""
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return None
    p = obj.get("payload") if isinstance(obj, dict) and "payload" in obj else obj
    if not isinstance(p, dict) or not p:
        return None
    app = p.get("bundleIdentifier") or ""
    artist = p.get("artist") or None
    return NowPlayingEvent(
        title=p.get("title") or None,
        artist=artist,
        album=p.get("album") or None,
        source_app=app,
        kind=classify(app, artist),
        duration_sec=p.get("duration"),
        position_sec=p.get("elapsedTime"),
        state="playing" if p.get("playing") else "paused",
    )


class MacOSSource:
    def __init__(self, script: str | None = None, framework: str | None = None):
        self._script = script or os.environ.get("CC_MR_ADAPTER_SCRIPT", "")
        self._framework = framework or os.environ.get("CC_MR_ADAPTER_FRAMEWORK", "")
        if not (self._script and self._framework):
            raise RuntimeError("set CC_MR_ADAPTER_SCRIPT and CC_MR_ADAPTER_FRAMEWORK (mediaremote-adapter paths)")

    async def events(self) -> AsyncIterator[NowPlayingEvent]:
        proc = await asyncio.create_subprocess_exec(
            PERL, self._script, self._framework, "stream",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert proc.stdout
            async for raw in proc.stdout:
                ev = parse_adapter_line(raw.decode("utf-8", "replace"))
                if ev:
                    yield ev
        finally:  # never leave the child behind
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
