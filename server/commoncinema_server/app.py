"""HTTP + WebSocket API. In-memory presence and fan-out (single process by design)."""
import asyncio
import os
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

from fastapi.responses import FileResponse
from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .db import DB
from .matching import Matcher

PRESENCE_TTL = 90.0          # seconds without an event before a user leaves the "live" list
RATE_MAX, RATE_WINDOW = 5, 10.0   # messages per user per window
MAX_TEXT = 500
AUTH_TIMEOUT = 5.0     # seconds to send the auth message after connecting


class NowPlaying(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    source_app: str = Field(max_length=200)
    state: Literal["playing", "paused", "stopped"]
    artist: str | None = Field(default=None, max_length=200)
    album: str | None = Field(default=None, max_length=200)
    kind: Literal["video", "music", "podcast", "unknown"] = "unknown"
    duration_sec: float | None = Field(default=None, ge=0)
    position_sec: float | None = Field(default=None, ge=0)


class SessionIn(BaseModel):
    nickname: str = Field(min_length=1, max_length=24)


def clean_nickname(n: str) -> str:
    n = "".join(ch for ch in n if ch.isprintable()).strip()
    if not n:
        raise HTTPException(422, "invalid nickname")
    return n


def create_app(db: DB | None = None, clock=time.monotonic, matcher: Matcher | None = None) -> FastAPI:
    app = FastAPI(title="CommonCinema")
    store = db or DB()
    matcher = matcher or Matcher(store, os.environ.get("TMDB_API_KEY"),
                                 tuple(os.environ.get("CC_TMDB_LANGS", "en-US").split(",")))
    presence: dict[int, dict] = {}                       # user_id -> state
    sockets: dict[str, dict[WebSocket, int]] = defaultdict(dict)   # room -> {ws: user_id}
    sent: dict[int, deque] = defaultdict(deque)          # user_id -> message times

    def user_of(authorization: str | None = Header(default=None)):
        token = authorization.removeprefix("Bearer ").strip() if authorization else ""
        row = store.user_by_token(token) if token else None
        if not row:
            raise HTTPException(401, "invalid token")
        return row

    def live_in(room_key: str) -> int:
        now = clock()
        return sum(1 for p in presence.values()
                   if p["room"] == room_key and p["state"] != "stopped" and now - p["seen"] <= PRESENCE_TTL)

    def allowed(user_id: int) -> bool:
        now, q = clock(), sent[user_id]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_MAX:
            return False
        q.append(now)
        return True

    @app.post("/api/session")
    def session(body: SessionIn):
        uid, token = store.create_user(clean_nickname(body.nickname))
        return {"userId": uid, "token": token}

    @app.post("/api/nowplaying")
    async def nowplaying(ev: NowPlaying, user=Depends(user_of)):
        if ev.state == "stopped":
            presence.pop(user["id"], None)
            return {"room": None}
        r = await matcher.resolve(ev.title, ev.artist, ev.kind)
        store.ensure_room(r.key, r.title, r.kind)
        presence[user["id"]] = {"room": r.key, "state": ev.state, "position": ev.position_sec, "seen": clock()}
        return {"room": {"key": r.key, "title": r.title, "kind": r.kind}}

    @app.get("/api/rooms/live")
    def live():
        counts: dict[str, int] = defaultdict(int)
        now = clock()
        for p in presence.values():
            if p["state"] != "stopped" and now - p["seen"] <= PRESENCE_TTL:
                counts[p["room"]] += 1
        out = []
        for key, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            room = store.room(key)
            if room:
                out.append({"key": key, "title": room["title"], "kind": room["kind"], "watching": n})
        return out

    @app.get("/api/rooms/{key}")
    def room(key: str):
        r = store.room(key)
        if not r:
            raise HTTPException(404, "room not found")
        return {"key": key, "title": r["title"], "kind": r["kind"], "watching": live_in(key),
                "messages": store.last_messages(key)}

    @app.websocket("/ws/rooms/{key}")
    async def ws_room(ws: WebSocket, key: str):
        # The token travels in the first message, never in the URL (URLs end up in proxy logs).
        await ws.accept()
        try:
            first = await asyncio.wait_for(ws.receive_json(), AUTH_TIMEOUT)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            await ws.close(code=4401)
            return
        token = first.get("token", "") if isinstance(first, dict) else ""
        row = store.user_by_token(token) if isinstance(token, str) and token else None
        if not row or not store.room(key):
            await ws.close(code=4401)
            return
        sockets[key][ws] = row["id"]
        try:
            while True:
                data = await ws.receive_json()
                text = str(data.get("text", "")).strip()
                if not text or len(text) > MAX_TEXT:
                    await ws.send_json({"type": "error", "code": "invalid_text"})
                    continue
                if not allowed(row["id"]):
                    await ws.send_json({"type": "error", "code": "rate_limited"})
                    continue
                p = presence.get(row["id"])
                pos = p["position"] if p and p["room"] == key else None
                msg = store.add_message(key, row["id"], row["nickname"], text, bool(data.get("spoiler")), pos)
                for peer in list(sockets[key]):
                    try:
                        await peer.send_json({"type": "message", **msg})
                    except Exception:
                        sockets[key].pop(peer, None)
        except WebSocketDisconnect:
            pass
        finally:
            sockets[key].pop(ws, None)

    dist = Path(os.environ.get("CC_WEB_DIST", "")).resolve() if os.environ.get("CC_WEB_DIST") else None
    if dist and (dist / "index.html").is_file():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):   # static files from the web build, index.html for client-side routes
            f = (dist / path).resolve()
            return FileResponse(f if path and f.is_file() and dist in f.parents else dist / "index.html")

    return app
