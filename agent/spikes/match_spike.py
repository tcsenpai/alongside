"""Spike: how well do raw Now Playing titles match TMDB / MusicBrainz? (no secrets printed)"""
import os, re, httpx
from pathlib import Path

for line in Path(__file__).resolve().parents[2].joinpath(".env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"'))
KEY = os.environ["TMDB_API_KEY"]

# (raw Now Playing title, kind, expected substring of canonical title)
SAMPLE = [
    ("Breaking Bad S01E02 - Cat's in the Bag...", "tv", "Breaking Bad"),
    ("Stranger Things | Season 4 Episode 1", "tv", "Stranger Things"),
    ("The Office (US) 2x04 The Fire", "tv", "The Office"),
    ("Dark - Staffel 1 Folge 3", "tv", "Dark"),
    ("Inception (2010)", "movie", "Inception"),
    ("Il buono, il brutto, il cattivo", "movie", "buono"),
    ("Spirited Away - Official Trailer", "movie", "Spirited Away"),
    ("Parasite 2019 1080p", "movie", "Parasite"),
    ("Comedy Match", "video", None),
    ("How Neural Networks Learn - 3Blue1Brown", "video", None),
    ("The Last of Us - Season 1 Episode 3", "tv", "The Last of Us"),
    ("Oppenheimer", "movie", "Oppenheimer"),
    ("Bohemian Rhapsody", "music", "Bohemian Rhapsody"),
    ("Velvet - Boy Band", "music", "Boy Band"),
    ("Daft Punk - Get Lucky (Official Audio)", "music", "Get Lucky"),
    ("Blinding Lights", "music", "Blinding Lights"),
    ("Lex Fridman Podcast #400 - Elon Musk", "podcast", None),
    ("Dune: Part Two", "movie", "Dune"),
    ("Attack on Titan S4E28", "tv", "Attack on Titan"),
    ("Mr. Robot - 1x01 eps1.0_hellofriend.mov", "tv", "Mr. Robot"),
]
NOISE = re.compile(r"\b(official (trailer|audio|video)|1080p|720p|4k|hd|trailer)\b", re.I)
EP = re.compile(r"(?:S(\d{1,2})\s?E(\d{1,3})|(\d{1,2})x(\d{1,3})|Season\s?(\d+)\s?Episode\s?(\d+)|Staffel\s?(\d+)\s?Folge\s?(\d+))", re.I)

def parse(raw):
    m = EP.search(raw); ep = None
    s = raw
    if m:
        g = [x for x in m.groups() if x]; ep = (int(g[0]), int(g[1])); s = raw[:m.start()]
    s = NOISE.sub("", s); s = re.sub(r"\(\d{4}\)|\b(19|20)\d{2}\b", "", s)
    s = re.sub(r"\s*[-|:–]\s*$", "", s.strip()).strip(" -|")
    return s, ep

def tmdb(q):
    r = httpx.get("https://api.themoviedb.org/3/search/multi", params={"api_key": KEY, "query": q}, timeout=15)
    r.raise_for_status()
    return [x for x in r.json()["results"] if x.get("media_type") in ("tv", "movie")][:1]

def mb(q):
    import time
    for attempt in range(4):
        time.sleep(1.2)
        r = httpx.get("https://musicbrainz.org/ws/2/recording", params={"query": q, "fmt": "json", "limit": 1},
                  headers={"User-Agent": "commoncinema-spike/0.1"}, timeout=15)
        if r.status_code == 200:
            return r.json().get("recordings", [])
    return []

rows = []; hit = {"tv": [0, 0], "movie": [0, 0], "music": [0, 0]}
for raw, kind, exp in SAMPLE:
    q, ep = parse(raw)
    got = "-"
    if kind in ("tv", "movie"):
        res = tmdb(q)
        if res: got = (res[0].get("name") or res[0].get("title")) + f" [{res[0]['media_type']}]"
    elif kind == "music":
        res = mb(q)
        if res: got = f"{res[0]['title']} / {res[0]['artist-credit'][0]['name']}"
    ok = None
    if exp is not None and kind in hit:
        ok = exp.lower() in got.lower(); hit[kind][1] += 1; hit[kind][0] += ok
    rows.append((raw[:42], kind, q[:30], ep, got[:34], {True: "OK", False: "MISS", None: "n/a"}[ok]))
print(f"{'raw':42} {'kind':7} {'query':30} {'ep':8} {'top hit':34} res")
for r in rows: print(f"{r[0]:42} {r[1]:7} {r[2]:30} {str(r[3]):8} {r[4]:34} {r[5]}")
print({k: f"{a}/{b}" for k, (a, b) in hit.items()})
