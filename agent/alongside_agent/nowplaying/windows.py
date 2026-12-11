"""Windows: SMTC via winrt (GlobalSystemMediaTransportSessionManager). UNVERIFIED: not tested on real Windows."""
import asyncio
from typing import AsyncIterator

from .base import NowPlayingEvent, classify

_STATUS = {4: "playing", 5: "paused"}  # GlobalSystemMediaTransportControlsSessionPlaybackStatus


def to_event(app: str, title: str | None, artist: str | None, album: str | None, status: int,
             position_sec: float | None = None, duration_sec: float | None = None) -> NowPlayingEvent:
    return NowPlayingEvent(
        title=title or None, artist=artist or None, album=album or None, source_app=app,
        kind=classify(app, artist or None), duration_sec=duration_sec, position_sec=position_sec,
        state=_STATUS.get(status, "stopped"),
    )


class WindowsSource:
    async def events(self) -> AsyncIterator[NowPlayingEvent]:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M  # lazy

        mgr = await M.request_async()
        last: tuple | None = None
        while True:  # polling keeps the adapter small; switch to event handlers if latency matters
            s = mgr.get_current_session()
            if s:
                props = await s.try_get_media_properties_async()
                tl = s.get_timeline_properties()
                ev = to_event(s.source_app_user_model_id, props.title, props.artist, props.album_title,
                              int(s.get_playback_info().playback_status),
                              tl.position.total_seconds(), tl.end_time.total_seconds())
                key = (ev.title, ev.artist, ev.state)
                if key != last:
                    last = key
                    yield ev
            await asyncio.sleep(1.0)
