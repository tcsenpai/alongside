import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Mine, Session, createSession, fetchMe, fetchMine, loadSession, parseHandoff, renameMe, saveSession } from "./api";
import { KindIcon, Mark, Wordmark } from "./Brand";
import { DOCS_URL } from "./config";
import { LANGS } from "./i18n";
import Lobby from "./Lobby";
import RoomView from "./RoomView";
import { roomPath, useRoute } from "./route";

const input = "w-full rounded-lg bg-ink-900 border border-ink-700 px-3 py-2.5 outline-none focus:border-brand placeholder:text-ink-500";

function Steps() {
  const { t } = useTranslation();
  return (
    <ol className="space-y-3 text-sm text-ink-200">
      {(["s1", "s2", "s3"] as const).map((k, i) => (
        <li key={k} className="flex gap-3 items-start">
          <span className="mt-0.5 grid place-items-center size-5 shrink-0 rounded-full bg-ink-800 text-xs text-ink-400 tabular-nums">{i + 1}</span>
          {t(`welcome.${k}`)}
        </li>
      ))}
    </ol>
  );
}

/** First visit: pick a nickname and get a session. With `current` (the "Change" link) it only renames the same user, so the browser stays linked to the agent. */
function NicknameGate({ onDone, current, onCancel }: { onDone: (s: Session) => void; current?: Session; onCancel?: () => void }) {
  const { t } = useTranslation();
  const [name, setName] = useState(current?.nickname ?? ""); const [busy, setBusy] = useState(false); const [failed, setFailed] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); const n = name.trim(); if (!n || busy) return;
    setBusy(true); setFailed(false);
    try {
      const s = current ? { ...current, nickname: await renameMe(current.token, n) } : await createSession(n);
      saveSession(s); onDone(s);
    } catch { setFailed(true); } finally { setBusy(false); }
  };
  return (
    <main className="h-full overflow-y-auto grid place-items-center p-6">
      <div className="w-full max-w-sm space-y-8">
        <div className="space-y-3"><Wordmark size={40} /><p className="text-lg text-ink-200">{t("app.tagline")}</p></div>
        <Steps />
        <form onSubmit={submit} className="space-y-3">
          <label htmlFor="nick" className="block text-sm font-medium">{t("nickname.title")}</label>
          <input id="nick" autoFocus autoComplete="nickname" maxLength={24} value={name} onChange={(e) => setName(e.target.value)} placeholder={t("nickname.placeholder")} className={input} />
          <p className="text-xs text-ink-500">{t("nickname.hint")}</p>
          {failed && <p role="alert" className="text-sm text-brand">{t("errors.session")}</p>}
          <button disabled={!name.trim() || busy} className="w-full min-h-11 rounded-lg bg-brand text-brand-ink font-semibold hover:brightness-110 transition disabled:opacity-40 cursor-pointer disabled:cursor-default">{t("nickname.join")}</button>
          {onCancel && <button type="button" onClick={onCancel} className="w-full min-h-11 text-sm text-ink-400 hover:text-ink-100 cursor-pointer">{t("nickname.cancel")}</button>}
        </form>
        <p className="text-xs text-ink-500">{t("welcome.privacy")}</p>
      </div>
    </main>
  );
}

/** Polls where the user's own agent is, so a track change can be offered without moving anyone by force. */
function useMine(enabled: boolean): Mine {
  const [mine, setMine] = useState<Mine>(null);
  useEffect(() => {
    if (!enabled) { setMine(null); return; }   // without a session every poll would 401 and reload the page, wiping the nickname form
    let alive = true;
    const load = () => fetchMine().then((m) => alive && setMine(m)).catch(() => {});
    load(); const id = setInterval(load, 5000);
    return () => { alive = false; clearInterval(id); };
  }, [enabled]);
  return mine;
}

function FollowBanner({ mine, onJoin, onDismiss }: { mine: NonNullable<Mine>; onJoin: () => void; onDismiss: () => void }) {
  const { t } = useTranslation();
  return (
    <div role="status" className="rise shrink-0 flex items-center gap-3 px-4 py-2 bg-brand/10 border-b border-brand/30 text-sm">
      <KindIcon kind={mine.kind} className="text-brand shrink-0" />
      <span className="min-w-0 flex-1 line-clamp-2 leading-snug">{t("room.nowPlaying", { title: mine.title })}</span>
      <button onClick={onJoin} className="shrink-0 rounded-md bg-brand text-brand-ink font-semibold px-3 min-h-11 cursor-pointer hover:brightness-110 transition">{t("room.join")}</button>
      <button onClick={onDismiss} aria-label={t("room.dismiss")} className="shrink-0 size-11 -mr-2 grid place-items-center text-ink-400 hover:text-ink-100 cursor-pointer">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
      </button>
    </div>
  );
}

function EmptyPane({ hasRooms }: { hasRooms: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="m-auto text-center px-6 max-w-sm space-y-4">
      <div className="inline-grid place-items-center size-14 rounded-2xl bg-ink-900"><Mark size={32} /></div>
      <p className="text-ink-100">{t(hasRooms ? "lobby.pick" : "lobby.empty")}</p>
      <p className="text-sm text-ink-400">{t(hasRooms ? "lobby.pickHint" : "lobby.emptyHint")}</p>
      {!hasRooms && <a href={DOCS_URL} target="_blank" rel="noreferrer" className="inline-block rounded-lg border border-ink-700 px-4 py-2 text-sm hover:border-brand transition">{t("lobby.emptyAction")}</a>}
    </div>
  );
}

export default function App() {
  const { t, i18n } = useTranslation();
  const [session, setSession] = useState(loadSession); const [renaming, setRenaming] = useState(false);
  // "Open Alongside" in the tray arrives as /#t=<agent token>: adopt it so this browser and the agent are the same user.
  const [adopting, setAdopting] = useState(() => parseHandoff(location.hash));
  const [roomKey, go] = useRoute(); const [count, setCount] = useState(0);
  const mine = useMine(!!session); const [dismissed, setDismissed] = useState<string | null>(null);
  useEffect(() => { if (!roomKey) document.title = t("app.name"); }, [t, i18n.language, roomKey]);
  useEffect(() => {
    if (!adopting) return;
    history.replaceState(null, "", location.pathname + location.search);   // the token must not stay in the address bar or the history entry
    fetchMe(adopting).then((me) => { const s = { token: adopting, nickname: me.nickname, userId: me.userId }; saveSession(s); setSession(s); })
      .catch(() => {}).finally(() => setAdopting(null));   // an unknown token (e.g. server reset) falls through to the normal gate
  }, [adopting]);
  useEffect(() => {   // sessions saved before userId existed
    if (session && session.userId == null) fetchMe(session.token).then((me) => { const s = { ...session, userId: me.userId, nickname: me.nickname }; saveSession(s); setSession(s); }).catch(() => {});
  }, [session]);
  if (adopting) return <div className="h-full grid place-items-center"><div className="size-6 rounded-full border-2 border-ink-700 border-t-brand animate-spin" role="status" aria-label={t("room.loading")} /></div>;
  if (session && renaming) return <NicknameGate current={session} onDone={(s) => { setSession(s); setRenaming(false); }} onCancel={() => setRenaming(false)} />;
  if (!session) return <NicknameGate onDone={setSession} />;

  return (
    <div className="h-full flex">
      <aside className={`${roomKey ? "hidden md:flex" : "flex"} w-full md:w-80 shrink-0 flex-col border-r border-ink-800 bg-ink-950`}>
        <header className="flex items-center justify-between px-4 h-14 border-b border-ink-800">
          <button onClick={() => go(null)} aria-label={t("app.name")} className="min-h-11 cursor-pointer"><Wordmark size={26} /></button>
          <select aria-label={t("language.label")} value={i18n.language} onChange={(e) => i18n.changeLanguage(e.target.value)}
            className="bg-ink-900 text-sm rounded-md px-2 min-h-11 border border-ink-700 cursor-pointer">
            {Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </header>
        <Lobby active={roomKey} onOpen={(k) => go(roomPath(k))} onCount={setCount} />
        <footer className="px-4 h-14 flex items-center justify-between border-t border-ink-800 text-sm text-ink-400">
          <span className="flex items-center gap-2 min-w-0"><span className="size-2 rounded-full bg-brand shrink-0" /><span className="truncate">{session.nickname}</span></span>
          <button className="px-3 min-h-11 -mr-3 hover:text-ink-100 cursor-pointer" onClick={() => setRenaming(true)}>{t("nickname.change")}</button>
        </footer>
      </aside>
      <main className={`${roomKey ? "flex" : "hidden md:flex"} flex-1 min-w-0 flex-col bg-ink-950`}>
        {roomKey && mine && mine.key !== roomKey && dismissed !== mine.key && (
          <FollowBanner mine={mine} onJoin={() => go(roomPath(mine.key))} onDismiss={() => setDismissed(mine.key)} />
        )}
        {roomKey ? <RoomView key={roomKey} roomKey={roomKey} session={session} onBack={() => go(null)} /> : <EmptyPane hasRooms={count > 0} />}
      </main>
    </div>
  );
}
