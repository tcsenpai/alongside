"""Live check of Matcher against the real TMDB/MusicBrainz (reads TMDB_API_KEY from ../.env, prints no secrets)."""
import asyncio, os
from pathlib import Path
from commoncinema_server.db import DB
from commoncinema_server.matching import Matcher

for line in (Path(__file__).resolve().parents[2] / ".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"'))

SAMPLE = [  # (raw title, artist, kind, expected key prefix or None for "raw is fine")
    ("Breaking Bad S01E02 - Cat's in the Bag...", None, "video", "tmdb:tv:"),
    ("Stranger Things | Season 4 Episode 1", None, "video", "tmdb:tv:"),
    ("The Office (US) 2x04 The Fire", None, "video", None),
    ("Dark - Staffel 1 Folge 3", None, "video", "tmdb:tv:70523"),
    ("Inception (2010)", None, "video", "tmdb:movie:27205"),
    ("Il buono, il brutto, il cattivo", None, "video", "tmdb:movie:429"),
    ("Spirited Away - Official Trailer", None, "video", "tmdb:movie:129"),
    ("Parasite 2019 1080p", None, "video", "tmdb:movie:496243"),
    ("Comedy Match", None, "video", None),
    ("How Neural Networks Learn - 3Blue1Brown", None, "video", None),
    ("The Last of Us - Season 1 Episode 3", None, "video", "tmdb:tv:100088"),
    ("Oppenheimer", None, "video", "tmdb:movie:872585"),
    ("Dune: Part Two", None, "video", "tmdb:movie:693134"),
    ("Attack on Titan S4E28", None, "video", "tmdb:tv:1429"),
    ("Mr. Robot - 1x01 eps1.0_hellofriend.mov", None, "video", "tmdb:tv:62560"),
    ("Blinding Lights", "The Weeknd", "music", "mb:recording:"),
    ("Bohemian Rhapsody", "Queen", "music", "mb:recording:"),
    ("Get Lucky", "Daft Punk", "music", "mb:recording:"),
    ("Blinding Lights", None, "music", None),
    ("Lex Fridman Podcast #400", None, "podcast", None),
]

async def main():
    m = Matcher(DB(":memory:"), os.environ["TMDB_API_KEY"], langs=("en-US", "it-IT", "es-ES"))
    right = wrong = raw = 0
    for t, a, k, exp in SAMPLE:
        r = await m.resolve(t, a, k)
        if r.key.startswith("raw:"): verdict = "raw" if exp is None else "RAW(miss)"; raw += 1
        elif exp and r.key.startswith(exp): verdict = "ok"; right += 1
        else: verdict = "WRONG?"; wrong += 1
        print(f"{verdict:10} {t[:40]:40} -> {r.key:28} {r.title[:34]}")
    print(f"matched-right={right} wrong={wrong} raw={raw}")
asyncio.run(main())
