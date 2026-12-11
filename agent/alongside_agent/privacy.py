"""What may leave the machine. Only media metadata, only with consent, never from denied apps."""
from .config import Config
from .nowplaying import NowPlayingEvent

_FIELDS = ("title", "artist", "album", "source_app", "kind", "state", "duration_sec", "position_sec", "ts")


def should_share(cfg: Config, ev: NowPlayingEvent) -> bool:
    if not (cfg.consented and cfg.sharing) or not ev.title:
        return False
    app = ev.source_app.lower()
    return not any(d.lower() in app for d in cfg.deny_apps if d)


def payload(ev: NowPlayingEvent) -> dict:
    """Explicit allowlist: new fields on the event never leak by accident (url is deliberately excluded)."""
    return {k: getattr(ev, k) for k in _FIELDS if getattr(ev, k) is not None}
