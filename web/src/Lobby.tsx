import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Room, fetchLive } from "./api";
import { KindIcon } from "./Brand";
import { DOCS_URL } from "./config";

export default function Lobby({ active, onOpen, onCount }: { active: string | null; onOpen: (key: string) => void; onCount: (n: number) => void }) {
  const { t } = useTranslation();
  const [rooms, setRooms] = useState<Room[] | null>(null); const [q, setQ] = useState(""); const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    const load = () => fetchLive().then((r) => { if (alive) { setRooms(r); setFailed(false); } }).catch(() => alive && setFailed(true));   // keep the last list on screen when a poll fails
    load(); const id = setInterval(load, 5000);
    return () => { alive = false; clearInterval(id); };
  }, []);
  useEffect(() => { onCount(rooms?.length ?? 0); }, [rooms, onCount]);
  const shown = useMemo(() => (rooms ?? []).filter((r) => r.title.toLowerCase().includes(q.trim().toLowerCase())).sort((a, b) => b.watching - a.watching), [rooms, q]);
  return (
    <section className="flex-1 min-h-0 flex flex-col">
      <div className="px-4 pt-4 pb-2 space-y-3">
        <h2 className="flex items-center gap-2 text-xs uppercase tracking-wider text-ink-400">
          <span className="size-1.5 rounded-full bg-live live-dot" />{t("lobby.title")}
        </h2>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("lobby.search")} aria-label={t("lobby.search")}
          className="w-full min-h-11 rounded-lg bg-ink-900 border border-ink-700 px-3 text-sm outline-none focus:border-brand placeholder:text-ink-500" />
      </div>
      <ul className="flex-1 min-h-0 overflow-y-auto px-2 pb-2 space-y-0.5" aria-busy={rooms === null && !failed}>
        {failed && <li role="status" className="px-3 py-3 text-sm text-brand">{t("lobby.offline")}</li>}
        {rooms === null && !failed && [0, 1, 2].map((i) => <li key={i} className="h-14 mx-1 rounded-lg bg-ink-900/70 animate-pulse" />)}
        {shown.map((r) => (
          <li key={r.key} className="rise">
            <button onClick={() => onOpen(r.key)} aria-current={active === r.key ? "page" : undefined}
              className={`w-full min-h-14 text-left rounded-lg px-3 py-2 flex items-center gap-3 cursor-pointer transition-colors ${active === r.key ? "bg-ink-800" : "hover:bg-ink-900"}`}>
              <span className="grid place-items-center size-9 shrink-0 rounded-lg bg-ink-900 text-ink-400"><KindIcon kind={r.kind} /></span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm">{r.title}</span>
                <span className="block text-xs text-ink-400">{t(`kind.${r.kind}`)}</span>
              </span>
              <span className="flex items-center gap-1.5 text-xs text-ink-200 tabular-nums" title={t("lobby.watching", { count: r.watching })}>
                <span className="size-1.5 rounded-full bg-live" />{r.watching}
              </span>
            </button>
          </li>
        ))}
        {rooms !== null && !rooms.length && (
          <li className="px-3 py-6 text-sm text-ink-400 space-y-3"><p>{t("lobby.empty")}</p>
            <a href={DOCS_URL} target="_blank" rel="noreferrer" className="inline-block text-brand hover:underline">{t("lobby.emptyAction")}</a></li>
        )}
        {rooms !== null && rooms.length > 0 && !shown.length && <li className="px-3 py-6 text-sm text-ink-400">{t("lobby.searchEmpty")}</li>}
      </ul>
    </section>
  );
}
