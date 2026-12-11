import { useEffect, useState } from "react";

/** Tiny History-API router: `/` lobby, `/r/<key>` room. */
export const roomPath = (key: string) => `/r/${encodeURIComponent(key)}`;
export const parseRoute = (pathname: string): string | null => {
  const m = pathname.match(/^\/r\/(.+)$/);
  return m ? decodeURIComponent(m[1]) : null;
};
export function useRoute() {
  const [key, setKey] = useState(() => parseRoute(location.pathname));
  useEffect(() => {
    const on = () => setKey(parseRoute(location.pathname));
    addEventListener("popstate", on);
    return () => removeEventListener("popstate", on);
  }, []);
  const go = (to: string | null) => { history.pushState(null, "", to ?? "/"); setKey(to ? parseRoute(to) : null); };
  return [key, go] as const;
}
