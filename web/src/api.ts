export type Room = { key: string; title: string; kind: Kind; watching: number };
export type Kind = "video" | "music" | "podcast" | "unknown";
export type Message = { id: number; user: string; text: string; spoiler: boolean; positionSec: number | null; ts: number };
export type RoomDetail = Room & { messages: Message[] };
export type Session = { token: string; nickname: string };

const KEY = "cc.session";
export const loadSession = (): Session | null => { try { return JSON.parse(localStorage.getItem(KEY) ?? "null"); } catch { return null; } };
export const saveSession = (s: Session | null) => (s ? localStorage.setItem(KEY, JSON.stringify(s)) : localStorage.removeItem(KEY));

export async function createSession(nickname: string): Promise<Session> {
  const r = await fetch("/api/session", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ nickname }) });
  if (!r.ok) throw new Error("session");
  return { token: (await r.json()).token, nickname };
}
/** GET with the session token; a 401 means this server does not know us (reads need a nickname), so go back to the gate. */
async function authed(url: string): Promise<Response> {
  const token = loadSession()?.token;
  const r = await fetch(url, { headers: token ? { authorization: `Bearer ${token}` } : {} });
  if (r.status === 401) { saveSession(null); location.reload(); }
  return r;
}
export async function fetchLive(): Promise<Room[]> {
  const r = await authed("/api/rooms/live");
  return r.ok ? r.json() : [];
}
export async function fetchRoom(key: string): Promise<RoomDetail | null> {
  const r = await authed(`/api/rooms/${encodeURIComponent(key)}`);
  return r.ok ? r.json() : null;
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
