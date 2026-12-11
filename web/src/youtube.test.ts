import { expect, test } from "bun:test";
import { youtubeUrl } from "./youtube";

const room = (key: string, kind: any, title = "The Weeknd - Blinding Lights") => ({ key, kind, title });

test("music rooms link to a YouTube search of the title", () => {
  expect(youtubeUrl(room("mb:recording:1", "music"))).toBe("https://www.youtube.com/results?search_query=The%20Weeknd%20-%20Blinding%20Lights");
  expect(youtubeUrl(room("raw:music:abc", "music"))).not.toBeNull();
});
test("unmatched video rooms link, matched films and series do not", () => {
  expect(youtubeUrl(room("raw:video:abc", "video", "How to cook rice"))).not.toBeNull();
  expect(youtubeUrl(room("tmdb:movie:27205", "video", "Inception"))).toBeNull();
  expect(youtubeUrl(room("tmdb:tv:1396:s01e02", "video", "Breaking Bad S01E02"))).toBeNull();
});
test("other kinds and empty titles never link; hostile titles are encoded", () => {
  expect(youtubeUrl(room("raw:podcast:abc", "podcast"))).toBeNull();
  expect(youtubeUrl(room("raw:unknown:abc", "unknown"))).toBeNull();
  expect(youtubeUrl(room("raw:music:abc", "music", "   "))).toBeNull();
  const u = youtubeUrl(room("raw:music:abc", "music", 'a&b=c"><script>#'))!;
  expect(new URL(u).searchParams.get("search_query")).toBe('a&b=c"><script>#');
  expect(new URL(u).host).toBe("www.youtube.com");
});
