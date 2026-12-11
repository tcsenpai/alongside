import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Room, fetchLive } from "./api";

export default function Lobby({ active, onOpen }: { active: string | null; onOpen: (key: string) => void }) {
  const { t } = useTranslation();
  const [rooms, setRooms] = useState<Room[]>([]); const [q, setQ] = useState("");
  useEffect(() => {
    let alive = true;
    const load = () => fetchLive().then((r) => alive && setRooms(r)).catch(() => {});
    load(); const id = setInterval(load, 5000);
    return () => { alive = false; clearInterval(id); };
  }, []);
  const shown = useMemo(() => rooms.filter((r) => r.title.toLowerCase().includes(q.trim().toLowerCase())), [rooms, q]);
  return (
    <section className="flex-1 min-h-0 flex flex-col">
      <div className="px-4 pt-4 pb-2 space-y-3">
        <h2 className="text-xs uppercase tracking-wider text-zinc-500">{t("lobby.title")}</h2>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("lobby.search")} aria-label={t("lobby.search")}
          className="w-full rounded-md bg-zinc-900 border border-zinc-800 px-3 py-1.5 text-sm outline-none focus:border-amber-500" />
      </div>
      <ul className="flex-1 min-h-0 overflow-y-auto px-2 pb-2">
        {shown.map((r) => (
          <li key={r.key}>
            <button onClick={() => onOpen(r.key)} className={`w-full text-left rounded-md px-3 py-2 ${active === r.key ? "bg-zinc-900" : "hover:bg-zinc-900/60"}`}>
              <div className="truncate text-sm">{r.title}</div>
              <div className="flex gap-2 text-xs text-zinc-500"><span>{t(`kind.${r.kind}`)}</span><span>·</span><span>{t("lobby.watching", { count: r.watching })}</span></div>
            </button>
          </li>
        ))}
        {!shown.length && <li className="px-3 py-6 text-sm text-zinc-500">{t("lobby.empty")}</li>}
      </ul>
    </section>
  );
}
