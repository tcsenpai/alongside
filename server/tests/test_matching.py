import asyncio

import httpx
import pytest

from alongside_server.db import DB
from alongside_server.matching import Matcher, cache_key, fold, lucene_escape, parse_video, raw_room, video_query


@pytest.mark.parametrize("raw,q,ep", [
    ("Breaking Bad S01E02 - Cat's in the Bag...", "Breaking Bad", (1, 2)),
    ("The Office (US) 2x04 The Fire", "The Office (US)", (2, 4)),
    ("Stranger Things | Season 4 Episode 1", "Stranger Things", (4, 1)),
    ("Dark - Staffel 1 Folge 3", "Dark", (1, 3)),
    ("Stagione 2 Episodio 5 Gomorra", "", (2, 5)),                      # marker first: nothing before it
    ("Inception (2010)", "Inception", None),
    ("Wonder Woman [1984]", "Wonder Woman", None),
    ("Blade Runner 2049", "Blade Runner 2049", None),       # a trailing year that belongs to the title
    ("Wonder Woman 1984", "Wonder Woman 1984", None),
    ("2001: A Space Odyssey", "2001: A Space Odyssey", None),
    ("1917", "1917", None),                                  # nothing left / purely numeric: keep
    ("1917 (2019)", "1917 (2019)", None),
    ("Parasite 2019 1080p", "Parasite", None),
    ("Spirited Away - Official Trailer", "Spirited Away", None),
    ("S01E02", "", (1, 2)),                                              # boundary: marker only
    ("", "", None),
])
def test_parse_video(raw, q, ep):
    assert parse_video(raw) == (q, ep)


def test_video_query_year_and_cache_key():
    assert video_query("Dune (2021)") == ("Dune", None, 2021)
    assert video_query("Parasite 2019 1080p") == ("Parasite", None, 2019)
    assert video_query("Blade Runner 2049")[2] is None
    assert cache_key("Dune (1984)", None, "video") != cache_key("Dune (2021)", None, "video")
    assert cache_key("Dune (2021)", None, "video") == cache_key("dune [2021] 1080p", None, "video")


def test_fold_strips_accents_and_punctuation():
    assert fold("Amélie — (2001)!") == "amelie 2001"


def tmdb(results_by_lang):
    calls = []
    def handler(req: httpx.Request):
        calls.append(dict(req.url.params))
        if req.url.host == "api.themoviedb.org":
            return httpx.Response(200, json={"results": results_by_lang.get(req.url.params["language"], [])})
        return httpx.Response(500)
    return calls, httpx.AsyncClient(transport=httpx.MockTransport(handler))


def matcher(client, **kw):
    return Matcher(DB(":memory:"), tmdb_key="k", client=client, mb_interval=0, **kw)


async def test_exact_title_beats_more_popular_prefix_match():
    _, c = tmdb({"en-US": [{"media_type": "tv", "id": 1, "name": "Dark Shadows", "vote_count": 100, "popularity": 99},
                           {"media_type": "tv", "id": 70523, "name": "Dark", "vote_count": 100, "popularity": 20}]})
    r = await matcher(c).resolve("Dark - Staffel 1 Folge 3", None, "video")
    assert r.key == "tmdb:tv:70523:s01e03"


async def test_no_exact_match_falls_back_to_raw():
    _, c = tmdb({"en-US": [{"media_type": "movie", "id": 5, "title": "Comedy Central Roast", "vote_count": 100, "popularity": 50}]})
    r = await matcher(c).resolve("Comedy Match", None, "video")
    assert r.key.startswith("raw:video:")


async def test_episode_marker_prefers_tv_over_movie_with_same_title():
    _, c = tmdb({"en-US": [{"media_type": "movie", "id": 9, "title": "Fargo", "vote_count": 100, "popularity": 90},
                           {"media_type": "tv", "id": 60622, "name": "Fargo", "vote_count": 100, "popularity": 10}]})
    assert (await matcher(c).resolve("Fargo S02E01", None, "video")).key == "tmdb:tv:60622:s02e01"
    assert (await matcher(c).resolve("Fargo (1996)", None, "video")).key == "tmdb:movie:9"   # no marker: popularity wins


async def test_language_fallback_uses_next_language():
    calls, c = tmdb({"es-ES": [{"media_type": "movie", "id": 429, "title": "El bueno, el feo y el malo", "vote_count": 100, "popularity": 30}]})
    r = await matcher(c, langs=("en-US", "es-ES")).resolve("El bueno, el feo y el malo", None, "video")
    assert r.key == "tmdb:movie:429" and [x["language"] for x in calls] == ["en-US", "es-ES"]


class Clk:
    t = 1_000_000.0
    def __call__(self): return self.t


async def test_cache_avoids_second_request():
    calls, c = tmdb({"en-US": [{"media_type": "movie", "id": 1, "title": "Inception", "vote_count": 100, "popularity": 1}]})
    m = matcher(c)
    await m.resolve("Inception (2010)", None, "video"); await m.resolve("inception [2010] 1080p", None, "video")
    assert len(calls) == 1


async def test_cache_ttls_positive_30d_negative_24h():
    clk = Clk()
    calls, c = tmdb({"en-US": [{"media_type": "movie", "id": 1, "title": "Inception", "vote_count": 100, "popularity": 1}]})
    m = matcher(c, clock=clk)
    await m.resolve("Inception", None, "video"); await m.resolve("Nothing Here", None, "video")
    assert len(calls) == 2
    clk.t += 86400 - 1                       # both still cached just under a day
    await m.resolve("Inception", None, "video"); await m.resolve("Nothing Here", None, "video")
    assert len(calls) == 2
    clk.t += 2                               # the no-match entry expires, the match does not
    await m.resolve("Inception", None, "video"); await m.resolve("Nothing Here", None, "video")
    assert [x["query"] for x in calls] == ["Inception", "Nothing Here", "Nothing Here"]
    clk.t += 30 * 86400
    await m.resolve("Inception", None, "video")
    assert len(calls) == 4


async def test_transient_failure_is_cached_briefly():
    clk, n = Clk(), []
    def boom(r): n.append(1); return httpx.Response(503)
    m = matcher(httpx.AsyncClient(transport=httpx.MockTransport(boom)), clock=clk)
    assert (await m.resolve("Oppenheimer", None, "video")).key.startswith("raw:")
    await m.resolve("Oppenheimer", None, "video")
    assert len(n) == 1                       # heartbeats do not re-hit a failing API
    clk.t += 61
    await m.resolve("Oppenheimer", None, "video")
    assert len(n) == 2


async def test_raw_without_tmdb_key_is_not_cached():
    _, c = tmdb({})
    m = Matcher(DB(":memory:"), None, client=c)
    assert (await m.resolve("Inception", None, "video")).key.startswith("raw:")
    assert m.db.cache_get(cache_key("Inception", None, "video")) is None


async def test_year_picks_the_matching_release():
    _, c = tmdb({"en-US": [{"media_type": "movie", "id": 1, "title": "Dune", "release_date": "2021-09-15", "vote_count": 99, "popularity": 90},
                           {"media_type": "movie", "id": 2, "title": "Dune", "release_date": "1984-12-14", "vote_count": 99, "popularity": 10}]})
    assert (await matcher(c).resolve("Dune (1984)", None, "video")).key == "tmdb:movie:2"
    assert (await matcher(c).resolve("Dune", None, "video")).key == "tmdb:movie:1"       # no year: popularity as before


async def test_podcast_and_missing_key_skip_network():
    calls, c = tmdb({})
    assert (await matcher(c).resolve("Some Podcast #4", None, "podcast")).key.startswith("raw:podcast:")
    assert (await Matcher(DB(":memory:"), None, client=c).resolve("Inception", None, "video")).key.startswith("raw:")
    assert calls == []


def mb(recordings):
    def handler(req):
        assert req.url.host == "musicbrainz.org" and "alongside" in req.headers["user-agent"]
        return httpx.Response(200, json={"recordings": recordings})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


REC = [{"id": "abc", "title": "Blinding Lights", "artist-credit": [{"name": "The Weeknd"}]}]


async def test_music_needs_artist_and_exact_pair():
    m = matcher(mb(REC))
    assert (await m.resolve("Blinding Lights", "The Weeknd", "music")).key == "mb:recording:abc"
    assert (await matcher(mb(REC)).resolve("Blinding Lights", "A Girl Named Sue", "music")).key.startswith("raw:music:")  # wrong artist
    assert (await matcher(mb(REC)).resolve("Blinding Lights", None, "music")).key.startswith("raw:music:")                 # no artist
    assert (await matcher(mb(REC)).resolve("Blinding Light", "The Weeknd", "music")).key.startswith("raw:music:")          # title off by one char


def test_lucene_escape():
    assert lucene_escape('a"b (c) +d \\e: f/g && h') == r'a\"b \(c\) \+d \\e\: f\/g \&\& h'


async def test_music_query_is_escaped_and_artist_matches_whole_tokens():
    seen = []
    def handler(req):
        seen.append(req.url.params["query"])
        return httpx.Response(200, json={"recordings": [{"id": "z", "title": "Sober", "artist-credit": [{"name": "Stool Pigeon"}]}]})
    c = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    r = await matcher(c).resolve('So"ber', "Tool", "music")
    assert seen == [r'recording:"So\"ber" AND artist:"Tool"']
    assert (await matcher(c).resolve("Sober", "Tool", "music")).key.startswith("raw:music:")   # "tool" is inside "stool", not a token
    assert (await matcher(c).resolve("Sober", "Stool Pigeon", "music")).key == "mb:recording:z"


async def test_musicbrainz_queue_is_capped():
    gate = asyncio.Event()
    async def handler(req):
        await gate.wait()
        return httpx.Response(200, json={"recordings": []})
    m = matcher(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    tasks = [asyncio.create_task(m.resolve(f"Song {i}", "Artist", "music")) for i in range(25)]
    await asyncio.sleep(0.1)
    shed = [t for t in tasks if t.done()]
    assert len(shed) == 25 - 21 and all(t.result().key.startswith("raw:music:") for t in shed)   # 1 running + 20 queued
    assert m.db.cache_get(cache_key("Song 24", "Artist", "music")) is None                         # shed requests are not cached
    gate.set()
    await asyncio.gather(*tasks)


def test_raw_room_is_stable_across_cosmetic_differences():
    assert raw_room("Dune: Part Two 1080p", None, "video").key == raw_room("dune part two", None, "video").key


async def test_obscure_exact_title_needs_votes_unless_episode_marker():
    low = {"en-US": [{"media_type": "tv", "id": 254674, "name": "Comedy Match", "popularity": 3.4, "vote_count": 2}]}
    _, c = tmdb(low)
    assert (await matcher(c).resolve("Comedy Match", None, "video")).key.startswith("raw:")            # below threshold
    _, c = tmdb(low)
    assert (await matcher(c).resolve("Comedy Match S01E01", None, "video")).key == "tmdb:tv:254674:s01e01"
    edge = {"en-US": [{"media_type": "movie", "id": 7, "title": "Edge", "popularity": 1, "vote_count": 5}]}
    _, c = tmdb(edge)
    assert (await matcher(c).resolve("Edge", None, "video")).key == "tmdb:movie:7"                    # exactly MIN_VOTES passes
    edge["en-US"][0]["vote_count"] = 4
    _, c = tmdb(edge)
    assert (await matcher(c).resolve("Edge", None, "video")).key.startswith("raw:")                   # one below
