"""Scripted source for development and CI: no OS access."""
import asyncio
from typing import AsyncIterator, Iterable

from .base import NowPlayingEvent


class FakeSource:
    def __init__(self, script: Iterable[NowPlayingEvent], delay: float = 0.0):
        self._script, self._delay = list(script), delay

    async def events(self) -> AsyncIterator[NowPlayingEvent]:
        for ev in self._script:
            if self._delay:
                await asyncio.sleep(self._delay)
            yield ev
