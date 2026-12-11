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
export const fetchLive = async (): Promise<Room[]> => (await fetch("/api/rooms/live")).json();
export async function fetchRoom(key: string): Promise<RoomDetail | null> {
  const r = await fetch(`/api/rooms/${encodeURIComponent(key)}`);
  return r.ok ? r.json() : null;
}
/** Opens the room socket and authenticates with the first message (the token never goes in the URL). */
export function roomSocket(key: string, token: string): WebSocket {
  const s = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/rooms/${encodeURIComponent(key)}`);
  s.addEventListener("open", () => s.send(JSON.stringify({ token })));
  return s;
}
