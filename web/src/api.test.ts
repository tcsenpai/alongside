import { beforeEach, expect, test } from "bun:test";
import { fetchLive, fetchRoom, saveSession } from "./api";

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
