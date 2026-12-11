import type { Message } from "./api";

/** Union by id, oldest first: a refetch after a reconnect or a poll must never drop or duplicate what the socket already delivered. */
export function mergeMessages(a: Message[], b: Message[]): Message[] {
  const byId = new Map<number, Message>();
  for (const m of a) byId.set(m.id, m);
  for (const m of b) byId.set(m.id, m);
  return [...byId.values()].sort((x, y) => x.id - y.id);
}
