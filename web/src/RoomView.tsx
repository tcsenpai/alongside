import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Message, RoomDetail, Session, fetchRoom, roomSocket, saveSession } from "./api";
import { KindIcon } from "./Brand";
import { parseSpoilers } from "./spoiler";
import { youtubeUrl } from "./youtube";

const MAX = 500;
const GROUP_MS = 2 * 60 * 1000;   // messages from the same person within 2 min share one header
const clock = (s: number) => { const m = Math.floor(s / 60); return `${Math.floor(m / 60) ? Math.floor(m / 60) + ":" : ""}${String(m % 60).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`; };

function Spoiler({ text, label }: { text: string; label: string }) {
  const [open, setOpen] = useState(false);
  return open ? <span className="rounded bg-ink-800 px-1">{text}</span>
    : <button onClick={() => setOpen(true)} aria-label={label} title={label} className="rounded bg-ink-700 text-transparent select-none px-1 hover:bg-ink-500 cursor-pointer transition-colors">{text}</button>;
}

function Body({ m, label }: { m: Message; label: string }) {
  if (m.spoiler) return <Spoiler text={m.text} label={label} />;
  return <>{parseSpoilers(m.text).map((s, i) => s.spoiler ? <Spoiler key={i} text={s.text} label={label} /> : <span key={i}>{s.text}</span>)}</>;
}

export default function RoomView({ roomKey, session, onBack }: { roomKey: string; session: Session; onBack: () => void }) {
  const { t } = useTranslation();
  const [room, setRoom] = useState<RoomDetail | null | undefined>(undefined);
  const [msgs, setMsgs] = useState<Message[]>([]); const [text, setText] = useState(""); const [spoiler, setSpoiler] = useState(false);
  const [online, setOnline] = useState(true); const [err, setErr] = useState<string | null>(null); const [unseen, setUnseen] = useState(0);
  const ws = useRef<WebSocket | null>(null); const list = useRef<HTMLDivElement>(null); const stick = useRef(true);

  useEffect(() => { fetchRoom(roomKey).then((r) => { setRoom(r); setMsgs(r?.messages ?? []); }); }, [roomKey]);
  useEffect(() => { if (room) document.title = `${room.title} · ${t("app.name")}`; }, [room, t]);
  useEffect(() => {
    if (!room) return;
    let closed = false, retry = 0, timer: number;
    const connect = () => {
      const s = roomSocket(roomKey, session.token); ws.current = s;
      s.onopen = () => { retry = 0; setOnline(true); };
      s.onmessage = (e) => {
        const d = JSON.parse(e.data);
        if (d.type === "message") {
          setMsgs((m) => (m.some((x) => x.id === d.id) ? m : [...m, d]));
          if (!stick.current && d.user !== session.nickname) setUnseen((n) => n + 1);
        } else if (d.type === "error") { setErr(t(`errors.${d.code}`)); setTimeout(() => setErr(null), 2500); }
      };
      s.onclose = (e) => {
        if (closed) return;
        if (e.code === 4404) { setRoom(null); return; }   // the room closed (10 min empty): show "closed", keep the session
        if (e.code === 4401) { saveSession(null); location.assign("/"); return; }   // session unknown to this server: pick a nickname again
        setOnline(false); timer = window.setTimeout(connect, Math.min(1000 * 2 ** retry++, 10000));
      };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); ws.current?.close(); };
  }, [room, roomKey, session.token, session.nickname, t]);
  const toBottom = () => { list.current?.scrollTo({ top: list.current.scrollHeight }); setUnseen(0); };
  useEffect(() => { if (stick.current) toBottom(); }, [msgs]);

  const send = (e: React.FormEvent) => {
    e.preventDefault(); const v = text.trim();
    if (!v || ws.current?.readyState !== WebSocket.OPEN) return;
    ws.current.send(JSON.stringify({ text: v, spoiler })); setText(""); setSpoiler(false); stick.current = true;
  };

  if (room === undefined) return <div className="m-auto size-6 rounded-full border-2 border-ink-700 border-t-brand animate-spin" role="status" aria-label="loading" />;
  if (room === null) return (
    <div className="m-auto text-center space-y-3 px-6"><p className="text-ink-200">{t("room.notFound")}</p>
      <button onClick={onBack} className="text-brand hover:underline cursor-pointer">{t("room.back")}</button></div>
  );
  const left = MAX - text.length; const yt = youtubeUrl(room);
  return (
    <>
      <header className="h-14 shrink-0 flex items-center gap-3 px-4 border-b border-ink-800">
        <button onClick={onBack} className="md:hidden grid place-items-center size-11 -ml-3 text-ink-400 cursor-pointer" aria-label={t("room.back")}>
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M15 6l-6 6 6 6" /></svg>
        </button>
        <span className="grid place-items-center size-9 shrink-0 rounded-lg bg-ink-900 text-ink-400"><KindIcon kind={room.kind} /></span>
        <div className="min-w-0 flex-1"><h1 className="truncate font-medium leading-tight">{room.title}</h1>
          <p className="text-xs text-ink-400">{t(`kind.${room.kind}`)} · {t("room.here", { count: room.watching })}</p></div>
        {!online && <span role="status" className="text-xs text-brand shrink-0">{t("room.offline")}</span>}
        {yt && (
          <a href={yt} target="_blank" rel="noopener noreferrer" title={t("room.youtube")} aria-label={t("room.youtube")}
            className="shrink-0 inline-flex items-center gap-2 min-h-9 rounded-lg border border-ink-700 px-3 text-sm text-ink-200 hover:border-brand hover:text-ink-100 transition-colors">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="3.5" /><path d="M10.5 9.5v5l4-2.5z" /></svg>
            <span className="hidden sm:inline">{t("room.youtube")}</span>
          </a>
        )}
      </header>
      <div className="relative flex-1 min-h-0">
        <div ref={list} role="log" aria-live="polite" aria-label={room.title}
          onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; if (stick.current) setUnseen(0); }}
          className="h-full overflow-y-auto px-4 py-3">
          {!msgs.length && <p className="text-sm text-ink-400 text-center pt-10">{t("room.empty")}</p>}
          {msgs.map((m, i) => {
            const p = msgs[i - 1]; const head = !p || p.user !== m.user || m.ts - p.ts > GROUP_MS; const me = m.user === session.nickname;
            return (
              <div key={m.id} className={`text-sm leading-relaxed ${head ? "mt-3 first:mt-0" : "mt-0.5"}`}>
                {head && <div className="flex items-baseline gap-2">
                  <span className={`font-medium ${me ? "text-brand" : "text-mate"}`}>{m.user}</span>
                  {m.positionSec != null && <span className="text-xs text-ink-500 tabular-nums" title={t("room.atTime", { time: clock(m.positionSec) })}>{clock(m.positionSec)}</span>}
                </div>}
                <div className="text-ink-100 break-words"><Body m={m} label={t("room.spoilerReveal")} /></div>
              </div>
            );
          })}
        </div>
        {unseen > 0 && (
          <button onClick={toBottom} className="absolute bottom-3 left-1/2 -translate-x-1/2 rise rounded-full bg-brand text-brand-ink text-xs font-semibold px-4 py-2 shadow-lg cursor-pointer">
            {t("room.jump")} ({unseen})
          </button>
        )}
      </div>
      {err && <p role="status" className="px-4 pb-1 text-xs text-brand">{err}</p>}
      <form onSubmit={send} className="shrink-0 p-3 border-t border-ink-800 space-y-1.5">
        {spoiler && <p className="text-xs text-brand">{t("room.spoilerOn")}</p>}
        <div className="flex gap-2">
          <div className="relative flex-1 min-w-0">
            <input value={text} maxLength={MAX} onChange={(e) => setText(e.target.value)} placeholder={t("room.placeholder")} aria-label={t("room.placeholder")}
              className="w-full min-h-11 rounded-lg bg-ink-900 border border-ink-700 pl-3 pr-14 text-sm outline-none focus:border-brand placeholder:text-ink-500" />
            {left <= 60 && <span className={`absolute right-3 top-1/2 -translate-y-1/2 text-xs tabular-nums ${left <= 10 ? "text-brand" : "text-ink-500"}`} aria-label={t("room.limit", { left })}>{left}</span>}
          </div>
          <button type="button" aria-pressed={spoiler} onClick={() => setSpoiler(!spoiler)}
            className={`min-h-11 rounded-lg px-3 text-sm border cursor-pointer transition-colors ${spoiler ? "border-brand text-brand bg-brand/10" : "border-ink-700 text-ink-400 hover:text-ink-100"}`}>{t("room.spoiler")}</button>
          <button disabled={!text.trim() || !online} className="min-h-11 rounded-lg bg-brand text-brand-ink font-semibold px-4 text-sm hover:brightness-110 transition disabled:opacity-40 cursor-pointer disabled:cursor-default">{t("room.send")}</button>
        </div>
      </form>
    </>
  );
}
