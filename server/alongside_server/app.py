"""HTTP + WebSocket API. In-memory presence and fan-out (single process by design)."""
import asyncio
import os
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

from contextlib import suppress

from fastapi.responses import FileResponse, JSONResponse
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .db import DB
from .matching import Matcher

PRESENCE_TTL = 90.0          # seconds without an event before a user leaves the "live" list
RATE_MAX, RATE_WINDOW = 5, 10.0   # messages per user per window
MAX_TEXT = 500
AUTH_TIMEOUT = 5.0     # seconds to send the auth message after connecting
SESSION_MAX, SESSION_WINDOW = 10, 60.0   # POST /api/session per client IP
NP_MAX, NP_WINDOW = 6, 60.0              # POST /api/nowplaying per user (agent heartbeats are every 30 s)
MAX_BODY = 8 * 1024
MAX_SOCKETS_PER_USER = 3
SEND_TIMEOUT = 2.0     # a peer that cannot take a message in this long is dropped
PRUNE_EVERY = 3600.0
ROOM_TTL = 600.0       # a room nobody is in (no agent presence, no open chat tab) is deleted with its messages after this
SWEEP_EVERY = 10.0


class NowPlaying(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    source_app: str = Field(max_length=200)
    state: Literal["playing", "paused", "stopped"]
    artist: str | None = Field(default=None, max_length=200)
    album: str | None = Field(default=None, max_length=200)
    kind: Literal["video", "music", "podcast", "unknown"] = "unknown"
    duration_sec: float | None = Field(default=None, ge=0)
    position_sec: float | None = Field(default=None, ge=0)
    ts: int | None = None    # client epoch ms; lets the server drop events that arrive out of order


class SessionIn(BaseModel):
    nickname: str = Field(min_length=1, max_length=24)


def clean_nickname(n: str) -> str:
    n = "".join(ch for ch in n if ch.isprintable()).strip()
    if not n:
        raise HTTPException(422, "invalid nickname")
    return n


def create_app(db: DB | None = None, clock=time.monotonic, matcher: Matcher | None = None) -> FastAPI:
    app = FastAPI(title="Alongside")
    store = db or DB()
    matcher = matcher or Matcher(store, os.environ.get("TMDB_API_KEY"),
                                 tuple(os.environ.get("CC_TMDB_LANGS", "en-US").split(",")))
    presence: dict[int, dict] = {}                       # user_id -> state
    sockets: dict[str, dict[WebSocket, int]] = defaultdict(dict)   # room -> {ws: user_id}
    sent: dict[int, deque] = defaultdict(deque)          # user_id -> message times
    np_hits: dict[int, deque] = defaultdict(deque)       # user_id -> nowplaying request times
    session_hits: dict[str, deque] = defaultdict(deque)  # client ip -> session request times
    last_ts: dict[int, int] = {}                         # user_id -> last accepted client ts
    latest: dict[int, int] = defaultdict(int)            # user_id -> id of the newest nowplaying request
    trust_proxy = os.environ.get("CC_TRUST_PROXY") == "1"
    last_prune = [0.0]
    occupied_at: dict[str, float] = {}                   # room -> last time somebody was in it
    last_sweep: list[float | None] = [None]

    def prune():
        wall = time.time()
        if wall - last_prune[0] < PRUNE_EVERY:
            return
        last_prune[0] = wall
        store.prune(wall, {p["room"] for p in presence.values()})
        for buckets, window in ((sent, RATE_WINDOW), (np_hits, NP_WINDOW), (session_hits, SESSION_WINDOW)):
            for k in [k for k, q in buckets.items() if not q or clock() - q[-1] > window]:
                del buckets[k]

    prune()

    @app.middleware("http")
    async def body_cap(request: Request, call_next):
        if request.method in ("POST", "PUT", "PATCH"):
            declared = request.headers.get("content-length", "")
            if (declared.isdigit() and int(declared) > MAX_BODY) or len(await request.body()) > MAX_BODY:
                return JSONResponse({"detail": "body too large"}, status_code=413)
        return await call_next(request)

    def client_ip(request: Request) -> str:
        if trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
            return fwd.split(",")[0].strip()
        return request.client.host if request.client else ""

    def touch(key: str) -> None:
        occupied_at[key] = clock()

    def close_idle_rooms() -> None:
        now = clock()
        if last_sweep[0] is not None and now - last_sweep[0] < SWEEP_EVERY:
            return
        last_sweep[0] = now
        for key in store.room_keys():
            if live_in(key) > 0 or sockets.get(key):
                occupied_at[key] = now
            elif now - occupied_at.setdefault(key, now) >= ROOM_TTL:   # first seen empty (e.g. after a restart) starts the timer
                store.delete_room(key)
                occupied_at.pop(key, None)
                sockets.pop(key, None)

    def user_of(authorization: str | None = Header(default=None)):
        close_idle_rooms()
        token = authorization.removeprefix("Bearer ").strip() if authorization else ""
        row = store.user_by_token(token) if token else None
        if not row:
            raise HTTPException(401, "invalid token")
        return row

    def live_in(room_key: str) -> int:
        now = clock()
        return sum(1 for p in presence.values()
                   if p["room"] == room_key and p["state"] != "stopped" and now - p["seen"] <= PRESENCE_TTL)

    def allow(buckets: dict, key, limit: int, window: float) -> bool:
        now, q = clock(), buckets[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def allowed(user_id: int) -> bool:
        return allow(sent, user_id, RATE_MAX, RATE_WINDOW)

    @app.get("/api/health", include_in_schema=False)
    def health():
        return {"ok": True}

    @app.post("/api/session")
    def session(body: SessionIn, request: Request):
        prune()
        if not allow(session_hits, client_ip(request), SESSION_MAX, SESSION_WINDOW):
            raise HTTPException(429, "too many sessions")
        uid, token = store.create_user(clean_nickname(body.nickname))
        return {"userId": uid, "token": token}

    @app.post("/api/nowplaying")
    async def nowplaying(ev: NowPlaying, user=Depends(user_of)):
        prune()
        uid = user["id"]
        if not allow(np_hits, uid, NP_MAX, NP_WINDOW):
            raise HTTPException(429, "too many updates")
        if ev.ts is not None and ev.ts < last_ts.get(uid, ev.ts):
            return {"room": None, "ignored": True}      # older than what we already applied
        if ev.ts is not None:
            last_ts[uid] = ev.ts
        latest[uid] += 1
        me = latest[uid]
        if ev.state == "stopped":
            if old := presence.pop(uid, None):
                touch(old["room"])
            return {"room": None}
        r = await matcher.resolve(ev.title, ev.artist, ev.kind)
        if latest[uid] != me:                            # a newer event (e.g. stopped) landed while we resolved
            return {"room": None, "ignored": True}
        store.ensure_room(r.key, r.title, r.kind)
        if (old := presence.get(uid)) and old["room"] != r.key:
            touch(old["room"])
        presence[user["id"]] = {"room": r.key, "state": ev.state, "position": ev.position_sec, "seen": clock()}
        return {"room": {"key": r.key, "title": r.title, "kind": r.kind}}

    @app.get("/api/rooms/live")
    def live(user=Depends(user_of)):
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

    @app.get("/api/me")
    def me(user=Depends(user_of)):
        return {"userId": user["id"], "nickname": user["nickname"]}

    @app.patch("/api/me")
    def rename(body: SessionIn, user=Depends(user_of)):
        nick = clean_nickname(body.nickname)
        store.rename_user(user["id"], nick)
        return {"userId": user["id"], "nickname": nick}

    @app.get("/api/me/now")
    def my_room(user=Depends(user_of)):
        """The room this user's agent is in right now, so the web can offer to follow a track change."""
        p = presence.get(user["id"])
        room = store.room(p["room"]) if p and p["state"] != "stopped" and clock() - p["seen"] <= PRESENCE_TTL else None
        return {"room": {"key": p["room"], "title": room["title"], "kind": room["kind"]} if room else None}

    @app.get("/api/rooms/{key}")
    def room(key: str, user=Depends(user_of)):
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
        except asyncio.TimeoutError:
            await ws.close(code=4408)      # distinct from 4401 so the web client does not drop its session over a slow handshake
            return
        except (WebSocketDisconnect, ValueError, KeyError):   # KeyError: binary frame
            await ws.close(code=4401)
            return
        token = first.get("token", "") if isinstance(first, dict) else ""
        row = store.user_by_token(token) if isinstance(token, str) and token else None
        if not row:
            await ws.close(code=4401)
            return
        if not store.room(key):
            await ws.close(code=4404)      # closed or never existed: not an auth problem, so the web client must not drop its session
            return
        if sum(1 for room in sockets.values() for u in room.values() if u == row["id"]) >= MAX_SOCKETS_PER_USER:
            await ws.close(code=4429)
            return
        sockets[key][ws] = row["id"]
        await ws.send_json({"type": "ready"})   # lets a client (and the tests) know it is registered before it sends or expects broadcasts

        async def deliver(peer: WebSocket, payload: dict):
            try:
                await asyncio.wait_for(peer.send_json(payload), SEND_TIMEOUT)
            except Exception:
                sockets[key].pop(peer, None)
                with suppress(Exception):
                    await asyncio.wait_for(peer.close(code=1013), SEND_TIMEOUT)

        try:
            while True:
                try:
                    data = await ws.receive_json()
                except (ValueError, KeyError):   # bad JSON or binary frame: answer, do not crash the handler
                    data = None
                if not allowed(row["id"]):         # every frame counts, valid or not
                    await ws.send_json({"type": "error", "code": "rate_limited"})
                    continue
                text = str(data.get("text", "")).strip() if isinstance(data, dict) else ""
                if not text or len(text) > MAX_TEXT:
                    await ws.send_json({"type": "error", "code": "invalid_text"})
                    continue
                p = presence.get(row["id"])
                pos = p["position"] if p and p["room"] == key else None
                msg = store.add_message(key, row["id"], row["nickname"], text, bool(data.get("spoiler")), pos)
                await asyncio.gather(*(deliver(p, {"type": "message", **msg}) for p in list(sockets[key])))
        except WebSocketDisconnect:
            pass
        finally:
            sockets[key].pop(ws, None)
            touch(key)

    dist = Path(os.environ.get("CC_WEB_DIST", "")).resolve() if os.environ.get("CC_WEB_DIST") else None
    if dist and (dist / "index.html").is_file():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):   # static files from the web build, index.html for client-side routes
            if path.split("/")[0] in ("api", "ws"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            try:
                f = (dist / path).resolve()
                return FileResponse(f if path and f.is_file() and dist in f.parents else dist / "index.html")
            except (ValueError, OSError):   # e.g. NUL byte in the path
                raise HTTPException(404, "not found")

    return app
