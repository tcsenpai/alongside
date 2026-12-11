"""Raw Now Playing metadata -> canonical room. TMDB for video, MusicBrainz for music, raw hash as fallback.

Precision over recall: a wrong match puts strangers in the wrong room, a raw room just has fewer people.
So a TMDB/MusicBrainz hit is accepted only when its title equals the cleaned query (accent/punctuation folded).
"""
import asyncio
import hashlib
import json
import os
import re
import time
import unicodedata
from dataclasses import asdict, dataclass

import httpx

from .db import DB

_NOISE = re.compile(r"\b(official (trailer|audio|video|music video)|1080p|720p|2160p|4k|hd|trailer|remastered)\b|[\[(]\s*[\])]", re.I)
_EP = re.compile(r"(?:\bS(\d{1,2})\s?E(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b|Season\s?(\d+)\s?[,.-]?\s?Episode\s?(\d+)|Staffel\s?(\d+)\s?Folge\s?(\d+)|Temporada\s?(\d+)\s?Cap[ií]tulo\s?(\d+)|Stagione\s?(\d+)\s?Episodio\s?(\d+))", re.I)
MIN_VOTES = 5
_YEAR = re.compile(r"[(\[]?\b(19|20)\d{2}\b[)\]]?")


@dataclass(frozen=True)
class Resolved:
    key: str
    title: str
    kind: str


def normalize(title: str) -> str:
    s = _NOISE.sub("", title)
    return re.sub(r"\s+", " ", s).strip(" -|").strip()


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def parse_video(raw: str) -> tuple[str, tuple[int, int] | None]:
    """'Breaking Bad S01E02 - Cat's in the Bag' -> ('Breaking Bad', (1, 2))."""
    m = _EP.search(raw)
    ep, s = None, raw
    if m:
        g = [x for x in m.groups() if x]
        ep, s = (int(g[0]), int(g[1])), raw[:m.start()]
    s = _YEAR.sub("", _NOISE.sub("", s))
    return re.sub(r"\s+", " ", s).strip(" -|:").strip(), ep


def cache_key(title: str, artist: str | None, kind: str) -> str:
    """Key on the cleaned query, so 'Inception (2010)' and 'inception' share one lookup."""
    if kind == "music":
        return f"music|{fold(normalize(title))}|{fold(artist or '')}"
    q, ep = parse_video(title)
    return f"{kind}|{fold(q)}|{ep}"


def raw_room(title: str, artist: str | None, kind: str) -> Resolved:
    clean = normalize(title)
    basis = f"{fold(clean)}|{fold(artist or '')}"
    return Resolved(f"raw:{kind}:{hashlib.sha1(basis.encode()).hexdigest()[:12]}",
                    f"{artist} - {clean}" if artist else clean, kind)


class Matcher:
    def __init__(self, db: DB, tmdb_key: str | None = None, langs: tuple[str, ...] = ("en-US",),
                 client: httpx.AsyncClient | None = None, mb_interval: float = 1.1):
        self.db, self.key, self.langs = db, tmdb_key, langs
        self.http = client or httpx.AsyncClient(timeout=8)
        self._mb_lock, self._mb_last, self._mb_interval = asyncio.Lock(), 0.0, mb_interval

    async def resolve(self, title: str, artist: str | None, kind: str) -> Resolved:
        ck = cache_key(title, artist, kind)
        if (hit := self.db.cache_get(ck)) is not None:
            return Resolved(**json.loads(hit))
        try:
            res = await (self._music(title, artist) if kind == "music" else self._video(title, kind))
        except (httpx.HTTPError, ValueError, KeyError):
            return raw_room(title, artist, kind)      # transient failure: do not cache, retry next event
        res = res or raw_room(title, artist, kind)
        self.db.cache_set(ck, json.dumps(asdict(res)))
        return res

    async def _video(self, raw: str, kind: str) -> Resolved | None:
        if not self.key or kind == "podcast":
            return None
        q, ep = parse_video(raw)
        if not q:
            return None
        for lang in self.langs:
            r = await self.http.get("https://api.themoviedb.org/3/search/multi",
                                    params={"api_key": self.key, "query": q, "language": lang})
            r.raise_for_status()
            cands = [c for c in r.json().get("results", []) if c.get("media_type") in ("tv", "movie")][:8]
            cands = [c for c in cands if fold(q) in {fold(c.get("title") or c.get("name") or ""),
                                                     fold(c.get("original_title") or c.get("original_name") or "")}]
            if not ep:   # obscure exact-title hits (generic video names) would pull strangers together: need real traction
                cands = [c for c in cands if c.get("vote_count", 0) >= MIN_VOTES]
            if ep:   # an episode marker means a series
                cands = [c for c in cands if c["media_type"] == "tv"] or cands
            if cands:
                c = max(cands, key=lambda c: c.get("popularity", 0))
                name = c.get("title") or c.get("name")
                if c["media_type"] == "tv":
                    if ep:
                        return Resolved(f"tmdb:tv:{c['id']}:s{ep[0]:02d}e{ep[1]:02d}", f"{name} S{ep[0]:02d}E{ep[1]:02d}", "video")
                    return Resolved(f"tmdb:tv:{c['id']}", name, "video")
                return Resolved(f"tmdb:movie:{c['id']}", name, "video")
        return None

    async def _music(self, title: str, artist: str | None) -> Resolved | None:
        if not artist:
            return None            # title alone is too ambiguous (spike: wrong artist most of the time)
        async with self._mb_lock:  # MusicBrainz allows ~1 request per second
            wait = self._mb_last + self._mb_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            q = f'recording:"{title}" AND artist:"{artist}"'.replace("\\", "")
            r = await self.http.get("https://musicbrainz.org/ws/2/recording", params={"query": q, "fmt": "json", "limit": 5},
                                    headers={"User-Agent": f"commoncinema/0.1 ({os.environ.get('CC_CONTACT_URL', 'self-hosted community server')})"})
            self._mb_last = time.monotonic()
        r.raise_for_status()
        for rec in r.json().get("recordings", []):
            names = " ".join(a.get("name", "") for a in rec.get("artist-credit", []) if isinstance(a, dict))
            if fold(rec.get("title", "")) == fold(normalize(title)) and fold(artist) in fold(names):
                return Resolved(f"mb:recording:{rec['id']}", f"{artist} - {rec['title']}", "music")
        return None
