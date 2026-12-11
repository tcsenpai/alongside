import asyncio
import time

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocket
from starlette.websockets import WebSocketDisconnect

from alongside_server import app as appmod
from alongside_server.app import create_app
from alongside_server.db import DB
from alongside_server.matching import Resolved

EV = {"title": "Breaking Bad S01E02", "source_app": "x", "state": "playing", "kind": "video", "position_sec": 42.0}


class Clock:
    t = 1000.0
    def __call__(self): return self.t


@pytest.fixture
def clock(): return Clock()


@pytest.fixture
def client(clock):
    return TestClient(create_app(DB(":memory:"), clock=clock))


def login(c, nick="ana"):
    r = c.post("/api/session", json={"nickname": nick}); assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["token"]


def test_session_nickname_boundaries(client):
    assert client.post("/api/session", json={"nickname": "a" * 24}).status_code == 200      # exact max
    assert client.post("/api/session", json={"nickname": "a" * 25}).status_code == 422      # just over
    assert client.post("/api/session", json={"nickname": ""}).status_code == 422
    assert client.post("/api/session", json={"nickname": "\x00\x07"}).status_code == 422    # only control chars


def test_nowplaying_requires_valid_token(client):
    assert client.post("/api/nowplaying", json=EV).status_code == 401
    assert client.post("/api/nowplaying", json=EV, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_nowplaying_rejects_invalid_payload(client):
    h, _ = login(client)
    assert client.post("/api/nowplaying", json={**EV, "state": "weird"}, headers=h).status_code == 422
    assert client.post("/api/nowplaying", json={**EV, "title": ""}, headers=h).status_code == 422
    assert client.post("/api/nowplaying", json={**EV, "position_sec": -1}, headers=h).status_code == 422


def test_same_title_same_room_and_live_counts(client):
    h1, _ = login(client, "a"); h2, _ = login(client, "b")
    r1 = client.post("/api/nowplaying", json=EV, headers=h1).json()["room"]
    r2 = client.post("/api/nowplaying", json={**EV, "title": "breaking bad s01e02 - 1080p"}, headers=h2).json()["room"]
    assert r1["key"] == r2["key"]
    live = client.get("/api/rooms/live", headers=h1).json()
    assert live == [{"key": r1["key"], "title": r1["title"], "kind": "video", "watching": 2}]


def test_presence_expires_and_stopped_leaves(client, clock):
    h, _ = login(client)
    client.post("/api/nowplaying", json=EV, headers=h)
    clock.t += appmod.PRESENCE_TTL            # exactly at the boundary: still live
    assert len(client.get("/api/rooms/live", headers=h).json()) == 1
    clock.t += 0.1                            # just over: gone
    assert client.get("/api/rooms/live", headers=h).json() == []
    client.post("/api/nowplaying", json=EV, headers=h)
    client.post("/api/nowplaying", json={**EV, "state": "stopped"}, headers=h)
    assert client.get("/api/rooms/live", headers=h).json() == []


def test_unknown_room_404(client):
    h, _ = login(client)
    assert client.get("/api/rooms/raw:video:nope", headers=h).status_code == 404


def test_reads_require_a_valid_token(client):
    h, _ = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    for url in ("/api/rooms/live", f"/api/rooms/{key}"):
        assert client.get(url).status_code == 401
        assert client.get(url, headers={"Authorization": "Bearer nope"}).status_code == 401
        assert client.get(url, headers=h).status_code == 200


def test_health_is_public(client):
    assert client.get("/api/health").status_code == 200


def test_chat_roundtrip_persisted_with_position(client):
    h1, t1 = login(client, "a"); h2, t2 = login(client, "b")
    key = client.post("/api/nowplaying", json=EV, headers=h1).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w1, client.websocket_connect(f"/ws/rooms/{key}") as w2:
        w1.send_json({"token": t1}); w2.send_json({"token": t2})
        assert w1.receive_json()["type"] == "ready" and w2.receive_json()["type"] == "ready"
        w1.send_json({"text": "wow", "spoiler": True})
        m1, m2 = w1.receive_json(), w2.receive_json()
    assert m1 == m2 and m1["type"] == "message" and m1["user"] == "a" and m1["spoiler"] is True
    assert m1["positionSec"] == 42.0            # taken from the sender's presence, not trusted from the client
    again = client.get(f"/api/rooms/{key}", headers=h1).json()["messages"]
    assert [m["text"] for m in again] == ["wow"]


def test_ws_rejects_bad_token_and_unknown_room(client):
    h, t = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    for url, first in ((f"/ws/rooms/{key}", {"token": "bad"}), (f"/ws/rooms/{key}", {"nope": 1}),
                       (f"/ws/rooms/{key}", {"token": 123}), (f"/ws/rooms/{key}", [1])):
        with client.websocket_connect(url) as w:
            w.send_json(first)
            with pytest.raises(WebSocketDisconnect) as e:
                w.receive_json()
            assert e.value.code == 4401


def test_ws_without_auth_message_is_dropped_after_timeout(client, monkeypatch):
    monkeypatch.setattr(appmod, "AUTH_TIMEOUT", 0.2)
    h, _ = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w:
        with pytest.raises(WebSocketDisconnect) as e:
            w.receive_json()
        assert e.value.code == 4408      # not 4401: the web client wipes its session on 4401


def test_ws_text_and_rate_limit_boundaries(client):
    h, t = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w:
        w.send_json({"token": t}); assert w.receive_json()["type"] == "ready"
        w.send_json({"text": "   "}); assert w.receive_json()["code"] == "invalid_text"
        w.send_json({"text": "x" * (appmod.MAX_TEXT + 1)}); assert w.receive_json()["code"] == "invalid_text"
        w.send_json({"text": "x" * appmod.MAX_TEXT}); assert w.receive_json()["type"] == "message"   # exact max ok
        for _ in range(appmod.RATE_MAX - 3):      # the two invalid frames above already counted
            w.send_json({"text": "hi"}); assert w.receive_json()["type"] == "message"
        w.send_json({"text": "one too many"}); assert w.receive_json()["code"] == "rate_limited"


def test_spa_serving_blocks_path_traversal_and_falls_back_to_index(tmp_path, monkeypatch):
    (tmp_path / "dist").mkdir(); (tmp_path / "dist" / "index.html").write_text("<html>app</html>")
    (tmp_path / "dist" / "a.js").write_text("js"); (tmp_path / "secret.txt").write_text("nope")
    monkeypatch.setenv("CC_WEB_DIST", str(tmp_path / "dist"))
    c = TestClient(create_app(DB(":memory:")))
    assert c.get("/a.js").text == "js"
    assert c.get("/r/raw:video:abc").text == "<html>app</html>"          # client route -> index
    assert "nope" not in c.get("/..%2fsecret.txt").text and "nope" not in c.get("/../secret.txt").text
    h, _ = login(c)
    assert c.get("/api/rooms/nope", headers=h).status_code == 404         # api routes unaffected
    assert c.get("/%00").status_code == 404                               # NUL byte used to raise ValueError -> 500
    for p in ("/api/nope", "/ws/nope"):
        r = c.get(p); assert r.status_code == 404 and r.json() == {"detail": "Not Found"}   # not index.html


def test_session_rate_limit_per_ip_and_window(client, clock):
    for _ in range(appmod.SESSION_MAX):
        assert client.post("/api/session", json={"nickname": "a"}).status_code == 200
    assert client.post("/api/session", json={"nickname": "a"}).status_code == 429
    clock.t += appmod.SESSION_WINDOW + 0.1
    assert client.post("/api/session", json={"nickname": "a"}).status_code == 200


def test_forwarded_for_is_ignored_unless_proxy_trusted(clock, monkeypatch):
    def burst(c):
        codes = [c.post("/api/session", json={"nickname": "a"}, headers={"X-Forwarded-For": f"9.9.9.{i}, 10.0.0.1"}).status_code
                 for i in range(appmod.SESSION_MAX + 1)]
        return codes[-1]
    assert burst(TestClient(create_app(DB(":memory:"), clock=clock))) == 429        # spoofed hops do not buy new buckets
    monkeypatch.setenv("CC_TRUST_PROXY", "1")
    assert burst(TestClient(create_app(DB(":memory:"), clock=clock))) == 200        # each client IP gets its own


def test_nowplaying_rate_limit_per_user(client):
    h1, _ = login(client, "a"); h2, _ = login(client, "b")
    for _ in range(appmod.NP_MAX):
        assert client.post("/api/nowplaying", json=EV, headers=h1).status_code == 200
    assert client.post("/api/nowplaying", json=EV, headers=h1).status_code == 429
    assert client.post("/api/nowplaying", json=EV, headers=h2).status_code == 200   # other users unaffected


def test_oversized_body_rejected(client):
    big = {"nickname": "a", "pad": "x" * (appmod.MAX_BODY + 1)}
    assert client.post("/api/session", json=big).status_code == 413
    assert client.post("/api/session", json={"nickname": "a", "pad": "x" * 1000}).status_code == 200
    chunks = (b'{"nickname":"a","pad":"' + b"x" * 1024, *[b"x" * 1024] * 8, b'"}')      # no Content-Length: declared size cannot be trusted
    r = client.post("/api/session", content=iter(chunks), headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_old_nowplaying_event_is_ignored(client):
    h, _ = login(client)
    r1 = client.post("/api/nowplaying", json={**EV, "ts": 2000}, headers=h).json()["room"]
    r = client.post("/api/nowplaying", json={**EV, "title": "Other Show S01E01", "ts": 1999}, headers=h)
    assert r.status_code == 200 and r.json() == {"room": None, "ignored": True}
    assert [x["key"] for x in client.get("/api/rooms/live", headers=h).json()] == [r1["key"]]
    assert client.post("/api/nowplaying", json={**EV, "ts": 2000}, headers=h).json()["room"] == r1      # equal ts is accepted
    assert client.post("/api/nowplaying", json={**EV, "title": "Other Show S01E01"}, headers=h).json()["room"]["key"] != r1["key"]  # no ts: as before


async def test_stopped_wins_over_older_playing_still_resolving():
    gate = asyncio.Event()

    class Slow:
        async def resolve(self, *a):
            await gate.wait()
            return Resolved("raw:video:x", "X", "video")

    app = create_app(DB(":memory:"), matcher=Slow())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {"Authorization": "Bearer " + (await c.post("/api/session", json={"nickname": "a"})).json()["token"]}
        playing = asyncio.create_task(c.post("/api/nowplaying", json=EV, headers=h))
        await asyncio.sleep(0.05)
        await c.post("/api/nowplaying", json={**EV, "state": "stopped"}, headers=h)
        gate.set()
        await playing
        assert (await c.get("/api/rooms/live", headers=h)).json() == []


def _room(client, nick="a"):
    h, t = login(client, nick)
    return client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"], t


def test_ws_malformed_frames_get_an_error_and_count_against_the_limit(client):
    key, t = _room(client)
    with client.websocket_connect(f"/ws/rooms/{key}") as w:
        w.send_json({"token": t}); assert w.receive_json()["type"] == "ready"
        w.send_text("not json"); assert w.receive_json()["code"] == "invalid_text"
        w.send_json([1, 2]); assert w.receive_json()["code"] == "invalid_text"
        w.send_bytes(b"\x00\x01"); assert w.receive_json()["code"] == "invalid_text"
        w.send_json({"text": "still alive"}); assert w.receive_json()["type"] == "message"      # 4 frames so far
        w.send_text("junk"); assert w.receive_json()["code"] == "invalid_text"                    # 5th: last allowed
        w.send_text("junk"); assert w.receive_json()["code"] == "rate_limited"                    # invalid frames are not free


def test_ws_max_three_sockets_per_user(client):
    key, t = _room(client)
    def up(stack):
        w = stack.enter_context(client.websocket_connect(f"/ws/rooms/{key}"))
        w.send_json({"token": t}); assert w.receive_json()["type"] == "ready"
        return w
    from contextlib import ExitStack
    with ExitStack() as st:
        for _ in range(appmod.MAX_SOCKETS_PER_USER):
            up(st)
        with client.websocket_connect(f"/ws/rooms/{key}") as extra:
            extra.send_json({"token": t})
            with pytest.raises(WebSocketDisconnect) as e:
                extra.receive_json()
            assert e.value.code == 4429


def test_ws_slow_peer_is_dropped_without_blocking_others(client, monkeypatch):
    monkeypatch.setattr(appmod, "SEND_TIMEOUT", 0.2)
    real = WebSocket.send_json

    async def send_json(self, data, *a, **kw):
        if self.headers.get("x-slow") and data.get("type") == "message":
            await asyncio.sleep(3)
        return await real(self, data, *a, **kw)
    monkeypatch.setattr(WebSocket, "send_json", send_json)
    key, t1 = _room(client, "a"); t2 = login(client, "b")[1]
    with client.websocket_connect(f"/ws/rooms/{key}", headers={"x-slow": "1"}) as slow, client.websocket_connect(f"/ws/rooms/{key}") as fast:
        slow.send_json({"token": t2}); fast.send_json({"token": t1})
        assert slow.receive_json()["type"] == "ready" and fast.receive_json()["type"] == "ready"
        time.sleep(0.2)
        t0 = time.monotonic()
        fast.send_json({"text": "hi"}); assert fast.receive_json()["type"] == "message"
        assert time.monotonic() - t0 < 1.5            # sequential awaits would have waited ~3 s for the slow peer first
        time.sleep(0.5)
        t0 = time.monotonic()
        fast.send_json({"text": "again"}); assert fast.receive_json()["text"] == "again"
        assert time.monotonic() - t0 < 1.0            # the slow peer is gone, not retried


def test_prune_runs_at_startup_and_keeps_rooms_with_messages():
    db = DB(":memory:")
    old = time.time() - 40 * 86400
    db._c.execute("INSERT INTO rooms(key,title,kind,created) VALUES ('empty','E','video',?),('chatty','C','video',?)", (old, old))
    db._c.execute("INSERT INTO messages(room_key,user_id,nickname,text,ts) VALUES ('chatty',1,'n','hi',?)", (old,))
    db.cache_set("stale", "{}", old); db.cache_set("fresh", "{}")
    create_app(db)
    assert db.room("empty") is None and db.room("chatty") is not None
    assert db.cache_get("stale") is None and db.cache_get("fresh") is not None


def test_me_now_follows_the_agent_presence(client):
    h, _ = login(client)
    assert client.get("/api/me/now").status_code == 401
    assert client.get("/api/me/now", headers=h).json() == {"room": None}
    a = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    assert client.get("/api/me/now", headers=h).json()["room"]["key"] == a
    b = client.post("/api/nowplaying", json={**EV, "title": "Dune: Part Two"}, headers=h).json()["room"]["key"]
    assert b != a and client.get("/api/me/now", headers=h).json()["room"]["key"] == b      # track change moves it
    client.post("/api/nowplaying", json={**EV, "state": "stopped"}, headers=h)
    assert client.get("/api/me/now", headers=h).json() == {"room": None}


def test_room_closes_ten_minutes_after_the_last_person_leaves(client, clock):
    h, t = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w:
        w.send_json({"token": t}); assert w.receive_json()["type"] == "ready"
        w.send_json({"text": "hello"}); w.receive_json()
        client.post("/api/nowplaying", json={**EV, "state": "stopped"}, headers=h)    # agent leaves, the chat tab stays open
        clock.t += appmod.ROOM_TTL * 3
        assert client.get(f"/api/rooms/{key}", headers=h).status_code == 200          # an open chat tab keeps the room alive
    clock.t += appmod.ROOM_TTL - 0.1                                                  # tab closed just now, almost 10 minutes
    assert client.get(f"/api/rooms/{key}", headers=h).status_code == 200
    clock.t += 11                                                                     # sweep interval passes, past the boundary
    assert client.get(f"/api/rooms/{key}", headers=h).status_code == 404
    again = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]  # same title later: a fresh empty room
    assert again == key and client.get(f"/api/rooms/{key}", headers=h).json()["messages"] == []


def test_room_with_a_live_agent_never_closes_and_track_change_starts_the_old_rooms_timer(client, clock):
    h, _ = login(client)
    a = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    for _ in range(3):                                   # heartbeats keep presence fresh across many TTLs
        clock.t += appmod.ROOM_TTL
        client.post("/api/nowplaying", json=EV, headers=h)
    assert client.get(f"/api/rooms/{a}", headers=h).status_code == 200
    b = client.post("/api/nowplaying", json={**EV, "title": "Dune: Part Two"}, headers=h).json()["room"]["key"]
    clock.t += appmod.ROOM_TTL - 15                      # old room empty since the change, not yet 10 minutes
    client.post("/api/nowplaying", json={**EV, "title": "Dune: Part Two"}, headers=h)
    assert client.get(f"/api/rooms/{a}", headers=h).status_code == 200
    clock.t += 30
    client.post("/api/nowplaying", json={**EV, "title": "Dune: Part Two"}, headers=h)
    assert client.get(f"/api/rooms/{a}", headers=h).status_code == 404
    assert client.get(f"/api/rooms/{b}", headers=h).status_code == 200


def test_unknown_room_socket_closes_4404_not_4401(client):
    h, t = login(client)
    with client.websocket_connect("/ws/rooms/raw:x:y") as w:
        w.send_json({"token": t})
        with pytest.raises(WebSocketDisconnect) as e:
            w.receive_json()
        assert e.value.code == 4404


def test_me_returns_and_renames_the_same_user_and_messages_carry_user_id(client):
    h, t = login(client, "ana")
    assert client.get("/api/me").status_code == 401 and client.patch("/api/me", json={"nickname": "x"}).status_code == 401
    me = client.get("/api/me", headers=h).json()
    assert me["nickname"] == "ana" and isinstance(me["userId"], int)
    assert client.patch("/api/me", json={"nickname": "  "}, headers=h).status_code == 422
    assert client.patch("/api/me", json={"nickname": "x" * 25}, headers=h).status_code == 422
    assert client.patch("/api/me", json={"nickname": "bea"}, headers=h).json() == {"userId": me["userId"], "nickname": "bea"}
    assert client.get("/api/me", headers=h).json()["nickname"] == "bea"           # same token, same user, new name
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w:
        w.send_json({"token": t}); assert w.receive_json()["type"] == "ready"
        w.send_json({"text": "hi"})
        live = w.receive_json()
    assert live["userId"] == me["userId"] and live["user"] == "bea"
    assert client.get(f"/api/rooms/{key}", headers=h).json()["messages"][0]["userId"] == me["userId"]   # persisted history too
