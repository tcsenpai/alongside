export type Room = { key: string; title: string; kind: Kind; watching: number };
export type Kind = "video" | "music" | "podcast" | "unknown";
export type Message = { id: number; userId: number; user: string; text: string; spoiler: boolean; positionSec: number | null; ts: number };
export type RoomDetail = Room & { messages: Message[] };
export type Session = { token: string; nickname: string; userId?: number };   // userId is missing on sessions saved before it existed

const KEY = "cc.session";
export const loadSession = (): Session | null => { try { return JSON.parse(localStorage.getItem(KEY) ?? "null"); } catch { return null; } };
export const saveSession = (s: Session | null) => (s ? localStorage.setItem(KEY, JSON.stringify(s)) : localStorage.removeItem(KEY));

export async function createSession(nickname: string): Promise<Session> {
  const r = await fetch("/api/session", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ nickname }) });
  if (!r.ok) throw new Error("session");
  const d = await r.json();
  return { token: d.token, nickname, userId: d.userId };
}
/** The tray's "Open Alongside" link carries the agent's own session as `#t=<token>` so the browser and the agent are one user.
 *  A fragment never reaches the server or its logs; the caller wipes it from the address bar. */
export function parseHandoff(hash: string): string | null {
  const t = new URLSearchParams(hash.replace(/^#/, "")).get("t");
  return t && /^[\w-]{16,128}$/.test(t) ? t : null;
}
export async function fetchMe(token: string): Promise<{ userId: number; nickname: string }> {
  const r = await fetch("/api/me", { headers: { authorization: `Bearer ${token}` } });
  if (!r.ok) throw new Error("me");
  return r.json();
}
export async function renameMe(token: string, nickname: string): Promise<string> {
  const r = await fetch("/api/me", { method: "PATCH", headers: { "content-type": "application/json", authorization: `Bearer ${token}` }, body: JSON.stringify({ nickname }) });
  if (!r.ok) throw new Error("rename");
  return (await r.json()).nickname;
}
/** GET with the session token; a 401 means this server does not know us (reads need a nickname), so go back to the gate. */
async function authed(url: string): Promise<Response> {
  const token = loadSession()?.token;
  const r = await fetch(url, { headers: token ? { authorization: `Bearer ${token}` } : {} });
  if (r.status === 401) { saveSession(null); location.reload(); }
  return r;
}
/** Network errors and 5xx throw so the UI can say "cannot reach the server" instead of showing an empty state. */
export async function fetchLive(): Promise<Room[]> {
  const r = await authed("/api/rooms/live");
  if (r.status === 401) return [];   // authed() is already reloading to the nickname gate
  if (!r.ok) throw new Error("live");
  return r.json();
}
/** null = the room does not exist (closed or never opened). */
export async function fetchRoom(key: string): Promise<RoomDetail | null> {
  const r = await authed(`/api/rooms/${encodeURIComponent(key)}`);
  if (r.status === 401 || r.status === 404) return null;
  if (!r.ok) throw new Error("room");
  return r.json();
}
/** Opens the room socket and authenticates with the first message (the token never goes in the URL). */
export function roomSocket(key: string, token: string): WebSocket {
  const s = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/rooms/${encodeURIComponent(key)}`);
  s.addEventListener("open", () => s.send(JSON.stringify({ token })));
  return s;
}
export type Mine = { key: string; title: string; kind: Kind } | null;
/** The room the user's own agent is in right now (null when nothing is shared). */
export async function fetchMine(): Promise<Mine> {
  const r = await authed("/api/me/now");
  return r.ok ? (await r.json()).room : null;
}
