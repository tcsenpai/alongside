import json

import httpx
import pytest

from commoncinema_agent.config import Config
from commoncinema_agent.nowplaying import NowPlayingEvent
from commoncinema_agent.nowplaying.fake import FakeSource
from commoncinema_agent.privacy import payload, should_share
from commoncinema_agent.sender import run


def ev(title="Dune", app="net.imput.helium", state="playing", **kw):
    return NowPlayingEvent(title=title, source_app=app, state=state, **kw)


def cfg(**kw):
    return Config(consented=True, sharing=True, token="tok", **kw)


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
    def __init__(self, status=200): self.calls, self.status = [], status
    def __call__(self, request: httpx.Request):
        self.calls.append((request.url.path, request.headers.get("authorization"), json.loads(request.content or b"{}")))
        if request.url.path == "/api/session":
            return httpx.Response(200, json={"userId": 1, "token": "newtok"})
        return httpx.Response(self.status, json={"room": None})


def client(rec): return httpx.AsyncClient(base_url="http://t", transport=httpx.MockTransport(rec))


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


async def test_creates_session_when_no_token_and_survives_server_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    rec = Recorder(status=500)
    c = Config(consented=True, sharing=True, nickname="ana")
    await run(FakeSource([ev("A")]), c, client(rec))      # must not raise
    assert c.token == "newtok" and rec.calls[0][0] == "/api/session"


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
