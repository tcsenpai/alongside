"""Room-key resolution. E5 will plug TMDB/MusicBrainz in front; for now every title gets a stable raw key."""
import hashlib
import re
from dataclasses import dataclass

_NOISE = re.compile(r"\b(official (trailer|audio|video)|1080p|720p|4k|hd)\b", re.I)


@dataclass(frozen=True)
class Resolved:
    key: str
    title: str
    kind: str


def normalize(title: str) -> str:
    s = _NOISE.sub("", title)
    return re.sub(r"\s+", " ", s).strip(" -|").strip()


def resolve(title: str, artist: str | None, kind: str) -> Resolved:
    clean = normalize(title)
    basis = f"{clean.lower()}|{(artist or '').lower().strip()}"
    key = f"raw:{kind}:{hashlib.sha1(basis.encode()).hexdigest()[:12]}"
    return Resolved(key=key, title=f"{artist} - {clean}" if artist else clean, kind=kind)
