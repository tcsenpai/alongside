import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Message, RoomDetail, Session, fetchRoom, roomSocket, saveSession } from "./api";
import { parseSpoilers } from "./spoiler";

const clock = (s: number) => { const m = Math.floor(s / 60); return `${Math.floor(m / 60) ? Math.floor(m / 60) + ":" : ""}${String(m % 60).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`; };

function Spoiler({ text, label }: { text: string; label: string }) {
  const [open, setOpen] = useState(false);
  return open ? <span>{text}</span>
    : <button onClick={() => setOpen(true)} title={label} className="rounded bg-zinc-700 text-transparent select-none px-1 hover:bg-zinc-600">{text}</button>;
}

function Body({ m, label }: { m: Message; label: string }) {
  if (m.spoiler) return <Spoiler text={m.text} label={label} />;
  return <>{parseSpoilers(m.text).map((s, i) => s.spoiler ? <Spoiler key={i} text={s.text} label={label} /> : <span key={i}>{s.text}</span>)}</>;
}

export default function RoomView({ roomKey, session, onBack }: { roomKey: string; session: Session; onBack: () => void }) {
  const { t } = useTranslation();
  const [room, setRoom] = useState<RoomDetail | null | undefined>(undefined);
  const [msgs, setMsgs] = useState<Message[]>([]); const [text, setText] = useState(""); const [spoiler, setSpoiler] = useState(false);
  const [online, setOnline] = useState(true); const [err, setErr] = useState<string | null>(null);
  const ws = useRef<WebSocket | null>(null); const list = useRef<HTMLDivElement>(null); const stick = useRef(true);

  useEffect(() => { fetchRoom(roomKey).then((r) => { setRoom(r); setMsgs(r?.messages ?? []); }); }, [roomKey]);
  useEffect(() => {
    if (!room) return;
    let closed = false, retry = 0, timer: number;
    const connect = () => {
      const s = roomSocket(roomKey, session.token); ws.current = s;
      s.onopen = () => { retry = 0; setOnline(true); };
      s.onmessage = (e) => {
        const d = JSON.parse(e.data);
        if (d.type === "message") setMsgs((m) => (m.some((x) => x.id === d.id) ? m : [...m, d]));
        else if (d.type === "error") { setErr(t(`errors.${d.code}`)); setTimeout(() => setErr(null), 2500); }
      };
      s.onclose = (e) => {
        if (closed) return;
        if (e.code === 4401) { saveSession(null); location.assign("/"); return; }   // session unknown to this server: pick a nickname again
        setOnline(false); timer = window.setTimeout(connect, Math.min(1000 * 2 ** retry++, 10000));
      };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); ws.current?.close(); };
  }, [room, roomKey, session.token, t]);
  useEffect(() => { if (stick.current) list.current?.scrollTo({ top: list.current.scrollHeight }); }, [msgs]);

  const send = (e: React.FormEvent) => {
    e.preventDefault(); const v = text.trim();
    if (!v || ws.current?.readyState !== WebSocket.OPEN) return;
    ws.current.send(JSON.stringify({ text: v, spoiler })); setText(""); setSpoiler(false);
  };

  if (room === undefined) return null;
  if (room === null) return <div className="m-auto text-zinc-400">{t("room.notFound")}</div>;
  return (
    <>
      <header className="h-14 shrink-0 flex items-center gap-3 px-4 border-b border-zinc-900">
        <button onClick={onBack} className="md:hidden text-zinc-400" aria-label={t("room.back")}>←</button>
        <div className="min-w-0"><h1 className="truncate font-medium">{room.title}</h1>
          <p className="text-xs text-zinc-500">{t(`kind.${room.kind}`)}{!online && ` · ${t("room.offline")}`}</p></div>
      </header>
      <div ref={list} onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}
        className="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-2">
        {!msgs.length && <p className="text-sm text-zinc-500 text-center pt-10">{t("room.empty")}</p>}
        {msgs.map((m) => (
          <div key={m.id} className="text-sm leading-relaxed">
            <span className={`font-medium ${m.user === session.nickname ? "text-amber-400" : "text-zinc-300"}`}>{m.user}</span>
            {m.positionSec != null && <span className="ml-2 text-xs text-zinc-600 tabular-nums">{clock(m.positionSec)}</span>}
            <div className="text-zinc-200 break-words"><Body m={m} label={t("room.spoilerReveal")} /></div>
          </div>
        ))}
      </div>
      {err && <p role="status" className="px-4 pb-1 text-xs text-amber-400">{err}</p>}
      <form onSubmit={send} className="shrink-0 flex gap-2 p-3 border-t border-zinc-900">
        <input value={text} maxLength={500} onChange={(e) => setText(e.target.value)} placeholder={t("room.placeholder")} aria-label={t("room.placeholder")}
          className="flex-1 min-w-0 rounded-md bg-zinc-900 border border-zinc-800 px-3 py-2 text-sm outline-none focus:border-amber-500" />
        <button type="button" aria-pressed={spoiler} onClick={() => setSpoiler(!spoiler)}
          className={`rounded-md px-3 text-sm border ${spoiler ? "border-amber-500 text-amber-400" : "border-zinc-800 text-zinc-400"}`}>{t("room.spoiler")}</button>
        <button disabled={!text.trim() || !online} className="rounded-md bg-amber-500 text-zinc-950 font-medium px-4 text-sm disabled:opacity-40">{t("room.send")}</button>
      </form>
    </>
  );
}
