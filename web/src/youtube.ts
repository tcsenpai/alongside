import type { Kind } from "./api";

/**
 * A YouTube search link for rooms where YouTube is a plausible place to listen: any music room, and unmatched
 * ("raw:") video rooms, which are usually web videos. TMDB-matched films and series are not on YouTube.
 * It is a search, not a deep link: the agent never sends URLs (docs/privacy.md).
 */
export function youtubeUrl(room: { key: string; title: string; kind: Kind }): string | null {
  const plausible = room.kind === "music" || (room.kind === "video" && room.key.startsWith("raw:"));
  const q = room.title.trim();
  return plausible && q ? `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}` : null;
}
