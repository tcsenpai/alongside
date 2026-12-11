import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from commoncinema_server import app as appmod
from commoncinema_server.app import create_app
from commoncinema_server.db import DB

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
    live = client.get("/api/rooms/live").json()
    assert live == [{"key": r1["key"], "title": r1["title"], "kind": "video", "watching": 2}]


def test_presence_expires_and_stopped_leaves(client, clock):
    h, _ = login(client)
    client.post("/api/nowplaying", json=EV, headers=h)
    clock.t += appmod.PRESENCE_TTL            # exactly at the boundary: still live
    assert len(client.get("/api/rooms/live").json()) == 1
    clock.t += 0.1                            # just over: gone
    assert client.get("/api/rooms/live").json() == []
    client.post("/api/nowplaying", json=EV, headers=h)
    client.post("/api/nowplaying", json={**EV, "state": "stopped"}, headers=h)
    assert client.get("/api/rooms/live").json() == []


def test_unknown_room_404(client):
    assert client.get("/api/rooms/raw:video:nope").status_code == 404


def test_chat_roundtrip_persisted_with_position(client):
    h1, t1 = login(client, "a"); h2, t2 = login(client, "b")
    key = client.post("/api/nowplaying", json=EV, headers=h1).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w1, client.websocket_connect(f"/ws/rooms/{key}") as w2:
        w1.send_json({"token": t1}); w2.send_json({"token": t2})
        w1.send_json({"text": "wow", "spoiler": True})
        m1, m2 = w1.receive_json(), w2.receive_json()
    assert m1 == m2 and m1["type"] == "message" and m1["user"] == "a" and m1["spoiler"] is True
    assert m1["positionSec"] == 42.0            # taken from the sender's presence, not trusted from the client
    again = client.get(f"/api/rooms/{key}").json()["messages"]
    assert [m["text"] for m in again] == ["wow"]


def test_ws_rejects_bad_token_and_unknown_room(client):
    h, t = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    for url, first in ((f"/ws/rooms/{key}", {"token": "bad"}), (f"/ws/rooms/raw:x:y", {"token": t}), (f"/ws/rooms/{key}", {"nope": 1}),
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
        assert e.value.code == 4401


def test_ws_text_and_rate_limit_boundaries(client):
    h, t = login(client)
    key = client.post("/api/nowplaying", json=EV, headers=h).json()["room"]["key"]
    with client.websocket_connect(f"/ws/rooms/{key}") as w:
        w.send_json({"token": t})
        w.send_json({"text": "   "}); assert w.receive_json()["code"] == "invalid_text"
        w.send_json({"text": "x" * (appmod.MAX_TEXT + 1)}); assert w.receive_json()["code"] == "invalid_text"
        w.send_json({"text": "x" * appmod.MAX_TEXT}); assert w.receive_json()["type"] == "message"   # exact max ok
        for _ in range(appmod.RATE_MAX - 1):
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
    assert c.get("/api/rooms/nope").status_code == 404                    # api routes unaffected
