"""Platform-neutral Now Playing model. Every OS adapter yields NowPlayingEvent."""
from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Literal, Protocol

Kind = Literal["video", "music", "podcast", "unknown"]
State = Literal["playing", "paused", "stopped"]

_MUSIC = ("spotify", "music", "tidal", "deezer", "amarok", "rhythmbox", "clementine", "strawberry", "foobar")
_PODCAST = ("podcast", "overcast", "pocketcasts", "castbox", "antennapod")
_VIDEO = ("vlc", "mpv", "iina", "netflix", "plex", "kodi", "jellyfin", "primevideo", "disney", "quicktime")


@dataclass(frozen=True)
class NowPlayingEvent:
    title: str | None
    source_app: str
    state: State
    artist: str | None = None
    album: str | None = None
    kind: Kind = "unknown"
    duration_sec: float | None = None
    position_sec: float | None = None
    url: str | None = None
    ts: int | None = None   # epoch ms when observed; stamped by the sender


class NowPlayingSource(Protocol):
    def events(self) -> AsyncIterator[NowPlayingEvent]: ...


def classify(source_app: str, artist: str | None = None) -> Kind:
    """Best-effort kind from the app id. Browsers stay 'unknown' unless an artist exists
    (a browser tab with an artist is usually music)."""
    app = source_app.lower()
    for hints, kind in ((_PODCAST, "podcast"), (_MUSIC, "music"), (_VIDEO, "video")):
        if any(h in app for h in hints):
            return kind  # type: ignore[return-value]
    return "music" if artist else "unknown"
