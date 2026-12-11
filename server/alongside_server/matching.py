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
_YEAR_BRACKET = re.compile(r"\s*[(\[]\s*((?:19|20)\d{2})\s*[)\]]")
_YEAR_TRAIL = re.compile(r"\s+((?:19|20)\d{2})\s*$")
_LUCENE = re.compile(r'([+\-!(){}\[\]^"~*?:\\/&|])')
TTL_POS, TTL_NEG, TTL_FAIL = 30 * 86400, 86400, 60   # real match / no match / transient upstream failure (seconds)
MB_MAX_QUEUE = 20   # requests allowed to wait behind the MusicBrainz lock


class _Busy(Exception):
    pass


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


def _tidy(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip(" -|:").strip()


def video_query(raw: str) -> tuple[str, tuple[int, int] | None, int | None]:
    """'Breaking Bad S01E02 - Cat's in the Bag' -> ('Breaking Bad', (1, 2), None); 'Dune (2021)' -> ('Dune', None, 2021).

    A year is split off only when bracketed, or bare after a release tag ('Parasite 2019 1080p'): a bare
    'Wonder Woman 1984' / 'Blade Runner 2049' is part of the title. Never when it would leave nothing or a number."""
    m = _EP.search(raw)
    ep, s = None, raw
    if m:
        g = [x for x in m.groups() if x]
        ep, s = (int(g[0]), int(g[1])), raw[:m.start()]
    cleaned = _NOISE.sub("", s)
    m = _YEAR_BRACKET.search(cleaned)
    if m:
        rest = cleaned[:m.start()] + cleaned[m.end():]
    elif cleaned != s:   # shortcut: bare trailing year only counts next to a release tag; upgrade if 'Inception 2010' must match
        m = _YEAR_TRAIL.search(cleaned)
        rest = cleaned[:m.start()] if m else ""
    year = None
    if m and _tidy(rest) and not _tidy(rest).isdigit():
        year, cleaned = int(m.group(1)), rest
    return _tidy(cleaned), ep, year


def parse_video(raw: str) -> tuple[str, tuple[int, int] | None]:
    return video_query(raw)[:2]


def cache_key(title: str, artist: str | None, kind: str) -> str:
    """Key on the cleaned query, so 'Inception (2010)' and 'inception' share one lookup."""
    if kind == "music":
        return f"music|{fold(normalize(title))}|{fold(artist or '')}"
    q, ep, year = video_query(title)
    return f"{kind}|{fold(q)}|{ep}|{year or ''}"


def lucene_escape(s: str) -> str:
    return _LUCENE.sub(r"\\\1", s)


def raw_room(title: str, artist: str | None, kind: str) -> Resolved:
    clean = normalize(title)
    basis = f"{fold(clean)}|{fold(artist or '')}"
    return Resolved(f"raw:{kind}:{hashlib.sha1(basis.encode()).hexdigest()[:12]}",
                    f"{artist} - {clean}" if artist else clean, kind)


class Matcher:
    def __init__(self, db: DB, tmdb_key: str | None = None, langs: tuple[str, ...] = ("en-US",),
                 client: httpx.AsyncClient | None = None, mb_interval: float = 1.1, clock=time.time):
        self.db, self.key, self.langs, self.clock = db, tmdb_key, langs, clock
        self._mb_inflight = 0
        self.http = client or httpx.AsyncClient(timeout=8)
        self._mb_lock, self._mb_last, self._mb_interval = asyncio.Lock(), 0.0, mb_interval

    async def resolve(self, title: str, artist: str | None, kind: str) -> Resolved:
        ck = cache_key(title, artist, kind)
        if (hit := self.db.cache_get(ck)) is not None:
            d = json.loads(hit[0])
            res = Resolved(**{k: d[k] for k in ("key", "title", "kind")})
            ttl = TTL_FAIL if d.get("fail") else TTL_NEG if res.key.startswith("raw:") else TTL_POS
            if self.clock() - hit[1] < ttl:
                return res
        try:
            res = await (self._music(title, artist) if kind == "music" else self._video(title, kind))
        except _Busy:
            return raw_room(title, artist, kind)      # shed load; not cached so the next event may still match
        except (httpx.HTTPError, ValueError, KeyError):
            res = raw_room(title, artist, kind)       # short-lived entry so heartbeats do not re-hit a failing API
            self.db.cache_set(ck, json.dumps({**asdict(res), "fail": True}), self.clock())
            return res
        res = res or raw_room(title, artist, kind)
        if kind == "music" or self.key:               # without a TMDB key raw is not a verdict: the key may be added later
            self.db.cache_set(ck, json.dumps(asdict(res)), self.clock())
        return res

    async def _video(self, raw: str, kind: str) -> Resolved | None:
        if not self.key or kind == "podcast":
            return None
        q, ep, year = video_query(raw)
        if not q:
            return None
        for lang in self.langs:
            r = await self.http.get("https://api.themoviedb.org/3/search/multi",
                                    params={"api_key": self.key, "query": q, "language": lang})
            r.raise_for_status()
            cands = [c for c in r.json().get("results", []) if c.get("media_type") in ("tv", "movie")][:8]
            cands = [c for c in cands if fold(q) in {fold(c.get("title") or c.get("name") or ""),
                                                     fold(c.get("original_title") or c.get("original_name") or "")}]
            if year:   # same title, different film: trust the release year when it narrows things down
                cands = [c for c in cands if (c.get("release_date") or c.get("first_air_date") or "")[:4] == str(year)] or cands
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
        if self._mb_inflight > MB_MAX_QUEUE:
            raise _Busy
        self._mb_inflight += 1
        try:
            async with self._mb_lock:  # MusicBrainz allows ~1 request per second
                wait = self._mb_last + self._mb_interval - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                q = f'recording:"{lucene_escape(title)}" AND artist:"{lucene_escape(artist)}"'
                r = await self.http.get("https://musicbrainz.org/ws/2/recording", params={"query": q, "fmt": "json", "limit": 5},
                                        headers={"User-Agent": f"alongside/0.1 ({os.environ.get('CC_CONTACT_URL', 'self-hosted community server')})"})
                self._mb_last = time.monotonic()
        finally:
            self._mb_inflight -= 1
        r.raise_for_status()
        for rec in r.json().get("recordings", []):
            names = " ".join(a.get("name", "") for a in rec.get("artist-credit", []) if isinstance(a, dict))
            fa = fold(artist)   # whole-token match: "tool" must not match "stool pigeon"
            if fold(rec.get("title", "")) == fold(normalize(title)) and fa and f" {fa} " in f" {fold(names)} ":
                return Resolved(f"mb:recording:{rec['id']}", f"{artist} - {rec['title']}", "music")
        return None
