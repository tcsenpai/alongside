import { beforeEach, expect, test } from "bun:test";
import { fetchLive, fetchRoom, parseHandoff, saveSession } from "./api";

const store = new Map<string, string>();
let reloads = 0, seen: Headers | null = null, status = 200;
beforeEach(() => {
  store.clear(); reloads = 0; seen = null; status = 200;
  (globalThis as any).localStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) };
  (globalThis as any).location = { reload: () => void reloads++ };
  (globalThis as any).fetch = async (_u: string, init?: RequestInit) => { seen = new Headers(init?.headers); return new Response(status === 200 ? "[]" : "no", { status }); };
});

test("reads send the session token", async () => {
  saveSession({ token: "tok", nickname: "ana" });
  await fetchLive(); expect(seen!.get("authorization")).toBe("Bearer tok");
  await fetchRoom("r:1"); expect(seen!.get("authorization")).toBe("Bearer tok");
});

test("401 clears the session and reloads to the nickname gate", async () => {
  saveSession({ token: "stale", nickname: "ana" }); status = 401;
  expect(await fetchLive()).toEqual([]);
  expect(await fetchRoom("r:1")).toBeNull();
  expect(store.has("cc.session")).toBe(false); expect(reloads).toBe(2);
});

test("5xx and network errors throw, 404 means no such room", async () => {
  saveSession({ token: "tok", nickname: "ana" });
  status = 404; expect(await fetchRoom("r:1")).toBeNull();
  status = 503; await expect(fetchRoom("r:1")).rejects.toThrow(); await expect(fetchLive()).rejects.toThrow();
  (globalThis as any).fetch = async () => { throw new TypeError("offline"); };
  await expect(fetchLive()).rejects.toThrow();
});

const tok = "A".repeat(43);
test("handoff fragment: valid token accepted, anything else ignored", () => {
  expect(parseHandoff(`#t=${tok}`)).toBe(tok);
  expect(parseHandoff(`#x=1&t=${tok}`)).toBe(tok);
  expect(parseHandoff("")).toBeNull();
  expect(parseHandoff("#t=")).toBeNull();
  expect(parseHandoff("#t=short")).toBeNull();                       // just below the minimum length
  expect(parseHandoff(`#t=${"a".repeat(15)}`)).toBeNull();
  expect(parseHandoff(`#t=${"a".repeat(16)}`)).not.toBeNull();       // exact lower bound
  expect(parseHandoff(`#t=${"a".repeat(129)}`)).toBeNull();          // just above the maximum
  expect(parseHandoff(`#t=${tok}<script>`)).toBeNull();             // hostile characters
  expect(parseHandoff("#/r/some-room")).toBeNull();
});
