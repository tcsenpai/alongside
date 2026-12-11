import httpx
import pytest

from commoncinema_server.db import DB
from commoncinema_server.matching import Matcher, cache_key, fold, parse_video, raw_room


@pytest.mark.parametrize("raw,q,ep", [
    ("Breaking Bad S01E02 - Cat's in the Bag...", "Breaking Bad", (1, 2)),
    ("The Office (US) 2x04 The Fire", "The Office (US)", (2, 4)),
    ("Stranger Things | Season 4 Episode 1", "Stranger Things", (4, 1)),
    ("Dark - Staffel 1 Folge 3", "Dark", (1, 3)),
    ("Stagione 2 Episodio 5 Gomorra", "", (2, 5)),                      # marker first: nothing before it
    ("Inception (2010)", "Inception", None),
    ("Parasite 2019 1080p", "Parasite", None),
    ("Spirited Away - Official Trailer", "Spirited Away", None),
    ("S01E02", "", (1, 2)),                                              # boundary: marker only
    ("", "", None),
])
def test_parse_video(raw, q, ep):
    assert parse_video(raw) == (q, ep)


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


async def test_cache_avoids_second_request_and_errors_are_not_cached():
    calls, c = tmdb({"en-US": [{"media_type": "movie", "id": 1, "title": "Inception", "vote_count": 100, "popularity": 1}]})
    m = matcher(c)
    await m.resolve("Inception (2010)", None, "video"); await m.resolve("inception", None, "video")
    assert len(calls) == 1
    bad = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    m2 = matcher(bad)
    assert (await m2.resolve("Oppenheimer", None, "video")).key.startswith("raw:")
    assert m2.db.cache_get(cache_key("Oppenheimer", None, "video")) is None


async def test_podcast_and_missing_key_skip_network():
    calls, c = tmdb({})
    assert (await matcher(c).resolve("Some Podcast #4", None, "podcast")).key.startswith("raw:podcast:")
    assert (await Matcher(DB(":memory:"), None, client=c).resolve("Inception", None, "video")).key.startswith("raw:")
    assert calls == []


def mb(recordings):
    def handler(req):
        assert req.url.host == "musicbrainz.org" and "commoncinema" in req.headers["user-agent"]
        return httpx.Response(200, json={"recordings": recordings})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


REC = [{"id": "abc", "title": "Blinding Lights", "artist-credit": [{"name": "The Weeknd"}]}]


async def test_music_needs_artist_and_exact_pair():
    m = matcher(mb(REC))
    assert (await m.resolve("Blinding Lights", "The Weeknd", "music")).key == "mb:recording:abc"
    assert (await matcher(mb(REC)).resolve("Blinding Lights", "A Girl Named Sue", "music")).key.startswith("raw:music:")  # wrong artist
    assert (await matcher(mb(REC)).resolve("Blinding Lights", None, "music")).key.startswith("raw:music:")                 # no artist
    assert (await matcher(mb(REC)).resolve("Blinding Light", "The Weeknd", "music")).key.startswith("raw:music:")          # title off by one char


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
