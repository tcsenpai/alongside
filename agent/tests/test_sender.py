import asyncio
import json
import threading

import httpx
import pytest

from alongside_agent.config import Config
from alongside_agent.nowplaying import NowPlayingEvent
from alongside_agent.nowplaying.fake import FakeSource
from alongside_agent.privacy import payload, should_share
from alongside_agent import sender
from alongside_agent.sender import request_stop, run


def ev(title="Dune", app="net.imput.helium", state="playing", **kw):
    return NowPlayingEvent(title=title, source_app=app, state=state, **kw)


def cfg(**kw):
    return Config(consented=True, sharing=True, tokens={"http://localhost": "tok"}, **kw)


@pytest.mark.parametrize("c,e,expected", [
    (cfg(), ev(), True),
    (Config(consented=False, sharing=True), ev(), False),          # no consent
    (Config(consented=True, sharing=False), ev(), False),          # paused from tray
    (cfg(), ev(title=None), False),                                # nothing to share
    (cfg(deny_apps=["helium"]), ev(), False),                      # denied app (case-insensitive substring)
    (cfg(deny_apps=["HELIUM"]), ev(app="net.imput.helium"), False),
    (cfg(deny_apps=[""]), ev(), True),                             # empty deny entry must not match everything
    (cfg(deny_apps=["spotify"]), ev(), True),
])
def test_should_share(c, e, expected):
    assert should_share(c, e) is expected


def test_payload_allowlist_excludes_url_and_none():
    p = payload(ev(artist=None, url="https://secret.example/watch?v=1", position_sec=3.0))
    assert "url" not in p and "artist" not in p and p["position_sec"] == 3.0


class Recorder:
    def __init__(self, status=200):
        self.calls, self.status, self.bodies, self.fail_stops = [], status, [], 0
    def __call__(self, request: httpx.Request):
        self.bodies.append(request.content.decode())
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path, request.headers.get("authorization"), body))
        if request.url.path == "/api/session":
            return httpx.Response(200, json={"userId": 1, "token": "newtok"})
        if body.get("state") == "stopped" and self.fail_stops > 0:
            self.fail_stops -= 1
            return httpx.Response(503)
        return httpx.Response(self.status, json={"room": None})


def nowplaying(rec): return [c[2] for c in rec.calls if c[0] == "/api/nowplaying"]


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr(sender, "STOP_BACKOFF", 0)


def client(rec, base="http://localhost"): return httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(rec))


async def test_posts_events_then_leaves_with_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    rec = Recorder()
    await run(FakeSource([ev("A"), ev("B")]), cfg(), client(rec))
    posts = [c for c in rec.calls if c[0] == "/api/nowplaying"]
    assert [p[2]["title"] for p in posts] == ["A", "B", "B"]
    assert posts[-1][2]["state"] == "stopped" and posts[0][1] == "Bearer tok"


async def test_denied_app_never_posted(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    rec = Recorder()
    await run(FakeSource([ev("A", app="com.private.app")]), cfg(deny_apps=["private"]), client(rec))
    assert rec.calls == []


async def test_pause_mid_stream_sends_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    rec, c = Recorder(), cfg()

    async def script():
        yield ev("A")
        c.sharing = False            # user pauses sharing from the tray
        yield ev("A", state="paused")
    class S:
        def events(self): return script()
    await run(S(), c, client(rec))
    states = [p[2]["state"] for p in rec.calls if p[0] == "/api/nowplaying"]
    assert states == ["playing", "stopped"]
    stop = [p[2] for p in rec.calls if p[0] == "/api/nowplaying"][-1]
    assert stop["title"] == "A" and stop["state"] == "stopped"      # the stop is built from what was shared


async def test_creates_session_when_no_token_and_survives_server_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    rec = Recorder(status=500)
    c = Config(consented=True, sharing=True, nickname="ana")
    await run(FakeSource([ev("A")]), c, client(rec))      # must not raise
    assert c.token_for("http://localhost") == "newtok" and rec.calls[0][0] == "/api/session"


async def test_wake_applies_tray_toggle_immediately(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    rec, c, wake, gate = Recorder(), cfg(), asyncio.Event(), asyncio.Event()

    async def script():
        yield ev("A")
        await gate.wait()            # keeps the stream open, no new events and no heartbeat soon
    class S:
        def events(self): return script()

    async def user():
        await asyncio.sleep(0.2)
        c.sharing = False; wake.set()            # pause from the tray
        await asyncio.sleep(0.2)
        c.sharing = True; wake.set()             # resume
        await asyncio.sleep(0.2)
        gate.set()
    await asyncio.gather(run(S(), c, client(rec), heartbeat=60, wake=wake), user())
    states = [p[2]["state"] for p in rec.calls if p[0] == "/api/nowplaying"]
    assert states[:3] == ["playing", "stopped", "playing"]       # left on pause, came back on resume, long before any heartbeat


async def test_stop_never_carries_data_from_a_denied_event():
    rec, c = Recorder(), cfg(deny_apps=["private"])
    secret = ev("SECRET-TITLE", app="com.private.app", artist="SECRET-ARTIST")
    await run(FakeSource([ev("A", artist="ArtistA"), secret]), c, client(rec))
    posts = nowplaying(rec)
    assert [p["state"] for p in posts] == ["playing", "stopped"]
    assert posts[-1]["title"] == "A" and posts[-1]["artist"] == "ArtistA" and posts[-1]["source_app"] == "net.imput.helium"
    assert not any(w in b for b in rec.bodies for w in ("SECRET", "com.private"))


async def test_stop_never_carries_data_from_unconsented_pause():
    rec, c = Recorder(), cfg()

    async def script():
        yield ev("A")
        c.sharing = False
        yield ev("PRIVATE-TITLE", artist="PRIVATE-ARTIST")
    class S:
        def events(self): return script()
    await run(S(), c, client(rec))
    assert not any("PRIVATE" in b for b in rec.bodies)


async def test_token_not_sent_to_a_different_origin():
    rec = Recorder()
    c = Config(consented=True, sharing=True, server_url="https://old.example", tokens={"https://old.example": "oldtok"})
    c.server_url = "https://new.example"      # user points the agent elsewhere
    await run(FakeSource([ev("A")]), c, client(rec, "https://new.example"))
    assert all(call[1] != "Bearer oldtok" for call in rec.calls)
    assert rec.calls[0][0] == "/api/session" and c.token_for("https://new.example") == "newtok"
    assert c.token_for("https://old.example") == "oldtok"            # kept for when it comes back


async def test_plain_http_to_remote_host_refused_unless_insecure():
    rec = Recorder()
    with pytest.raises(ValueError, match="insecure"):
        await run(FakeSource([ev("A")]), cfg(), client(rec, "http://192.168.1.5:8000"))
    assert rec.calls == []
    c = cfg(allow_insecure=True); c.tokens["http://192.168.1.5:8000"] = "t"
    await run(FakeSource([ev("A")]), c, client(rec, "http://192.168.1.5:8000"))
    assert rec.calls


@pytest.mark.parametrize("host", ["http://localhost:8000", "http://127.0.0.1:9", "http://[::1]:8000", "https://remote.example"])
async def test_loopback_and_https_allowed(host):
    rec = Recorder()
    await run(FakeSource([ev("A")]), Config(consented=True, sharing=True), client(rec, host))
    assert rec.calls


async def test_every_post_has_increasing_int_ms_ts(monkeypatch):
    clock = iter(range(1_000, 2_000))
    monkeypatch.setattr(sender, "now_ms", lambda: next(clock))
    rec = Recorder()
    await run(FakeSource([ev("A"), ev("B")]), cfg(), client(rec))
    ts = [p["ts"] for p in nowplaying(rec)]
    assert len(ts) == 3 and all(isinstance(t, int) for t in ts) and ts == sorted(set(ts))   # the stop gets its own fresh ts


async def test_stop_retries_then_succeeds():
    rec = Recorder(); rec.fail_stops = 2
    await run(FakeSource([ev("A")]), cfg(), client(rec))
    assert [p["state"] for p in nowplaying(rec)] == ["playing", "stopped", "stopped", "stopped"]


async def test_stop_gives_up_after_three_tries_and_is_retried_on_next_pass():
    rec, c, wake, gate = Recorder(), cfg(), asyncio.Event(), asyncio.Event()
    rec.fail_stops = 3

    async def script():
        yield ev("A")
        await gate.wait()
    class S:
        def events(self): return script()

    async def user():
        await asyncio.sleep(0.1)
        c.sharing = False; wake.set()      # first leave: 3 failures, server still thinks we are live
        await asyncio.sleep(0.2)
        wake.set()                         # next pass must try again (posted_live was not cleared)
        await asyncio.sleep(0.2)
        gate.set()
    await asyncio.gather(run(S(), c, client(rec), heartbeat=60, wake=wake), user())
    assert [p["state"] for p in nowplaying(rec)] == ["playing", "stopped", "stopped", "stopped", "stopped"]


async def test_source_crash_still_leaves():
    rec = Recorder()

    async def script():
        yield ev("A")
        raise RuntimeError("adapter died")
    class S:
        def events(self): return script()
    with pytest.raises(RuntimeError):
        await run(S(), cfg(), client(rec))
    assert [p["state"] for p in nowplaying(rec)] == ["playing", "stopped"]


async def test_heartbeat_advances_position_only_while_playing():
    rec, gate = Recorder(), asyncio.Event()

    async def script():
        yield ev("A", position_sec=10.0, duration_sec=10.2)
        await gate.wait()
    class S:
        def events(self): return script()

    async def stop_later():
        await asyncio.sleep(0.5); gate.set()
    await asyncio.gather(run(S(), cfg(), client(rec), heartbeat=0.15), stop_later())
    pos = [p["position_sec"] for p in nowplaying(rec) if p["state"] == "playing"]
    assert len(pos) >= 3 and pos[1] > pos[0] and max(pos) <= 10.2      # moves, clamped to duration
    ts = [p["ts"] for p in nowplaying(rec)]
    assert ts == sorted(ts) and len(set(ts)) == len(ts)


async def test_heartbeat_keeps_paused_position_frozen():
    rec, gate = Recorder(), asyncio.Event()

    async def script():
        yield ev("A", state="paused", position_sec=10.0)
        await gate.wait()
    class S:
        def events(self): return script()

    async def stop_later():
        await asyncio.sleep(0.4); gate.set()
    await asyncio.gather(run(S(), cfg(), client(rec), heartbeat=0.1), stop_later())
    pos = [p["position_sec"] for p in nowplaying(rec) if p["state"] == "paused"]
    assert len(pos) >= 3 and set(pos) == {10.0}


async def test_shutdown_leaves_and_cleans_source_before_loop_stops():
    """Tray Quit path: another thread asks the running loop to stop; stop must be posted and the source closed."""
    rec, closed, started = Recorder(), threading.Event(), threading.Event()

    async def script():
        try:
            yield ev("A")
            started.set()
            await asyncio.Event().wait()           # the real source blocks reading the adapter
        finally:
            closed.set()                           # stands in for killing the perl child
    class S:
        def events(self): return script()

    loop = asyncio.new_event_loop()
    stop, done = asyncio.Event(), threading.Event()

    def runner():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run(S(), cfg(), client(rec), stop=stop))
        finally:
            done.set()
    t = threading.Thread(target=runner, daemon=True); t.start()
    assert await asyncio.to_thread(started.wait, 3)
    assert await asyncio.to_thread(request_stop, loop, stop, done, 3.0)
    t.join(3)
    assert closed.is_set() and [p["state"] for p in nowplaying(rec)] == ["playing", "stopped"]
    loop.close()


async def test_position_ticks_of_the_same_track_are_throttled_but_changes_and_the_last_tick_still_go_out():
    rec = Recorder()
    script = [ev("A", position_sec=float(i)) for i in range(30)]       # a browser reporting its position every tick
    script += [ev("A", state="paused", position_sec=30.0), ev("B", position_sec=0.0)]   # a state change and a track change
    await run(FakeSource(script, delay=0.002), cfg(), client(rec), min_gap=0.05, heartbeat=5)
    posts = nowplaying(rec)
    titles_states = [(p["title"], p["state"]) for p in posts]
    assert titles_states[0] == ("A", "playing")
    assert ("A", "paused") in titles_states and ("B", "playing") in titles_states        # identity changes are never delayed
    assert len([p for p in posts if p["state"] == "playing" and p["title"] == "A"]) < 10   # 30 ticks collapse (an unthrottled run posts all 30)
    assert titles_states.index(("A", "paused")) < titles_states.index(("B", "playing"))
    assert posts[-1]["state"] == "stopped"


async def test_a_skipped_tick_is_sent_after_min_gap_even_if_the_player_goes_quiet():
    rec = Recorder()

    async def script():
        yield ev("A", position_sec=1.0)
        yield ev("A", position_sec=2.0)          # inside min_gap: skipped, but must not be lost
        await asyncio.sleep(0.3)                 # player goes silent; the heartbeat is far away, min_gap is not
    class S:
        def events(self): return script()
    await run(S(), cfg(), client(rec), min_gap=0.1, heartbeat=30)
    live = [p["position_sec"] for p in nowplaying(rec) if p["state"] == "playing"]
    assert abs(live[0] - 1.0) < 0.05 and live[1] >= 2.0 and len(live) == 2   # position keeps advancing while playing


def test_steady_rate_leaves_headroom_under_the_server_limit_of_6_posts_a_minute():
    assert 60 / sender.MIN_GAP <= 4 and 60 / sender.HEARTBEAT <= 4          # a track change or a stop must never be the post that hits 429
