import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Session, createSession, loadSession, saveSession } from "./api";
import { LANGS } from "./i18n";
import Lobby from "./Lobby";
import RoomView from "./RoomView";
import { roomPath, useRoute } from "./route";

function NicknameGate({ onDone }: { onDone: (s: Session) => void }) {
  const { t } = useTranslation();
  const [name, setName] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); const n = name.trim(); if (!n || busy) return;
    setBusy(true);
    try { const s = await createSession(n); saveSession(s); onDone(s); } finally { setBusy(false); }
  };
  return (
    <main className="h-full grid place-items-center p-6 text-zinc-100">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4">
        <h1 className="text-3xl font-semibold tracking-tight">{t("app.name")}</h1>
        <p className="text-zinc-400">{t("app.tagline")}</p>
        <div className="pt-4 space-y-2">
          <label htmlFor="nick" className="block text-sm font-medium">{t("nickname.title")}</label>
          <input id="nick" autoFocus maxLength={24} value={name} onChange={(e) => setName(e.target.value)} placeholder={t("nickname.placeholder")}
            className="w-full rounded-md bg-zinc-900 border border-zinc-800 px-3 py-2 outline-none focus:border-amber-500" />
          <p className="text-xs text-zinc-500">{t("nickname.hint")}</p>
        </div>
        <button disabled={!name.trim() || busy} className="w-full rounded-md bg-amber-500 text-zinc-950 font-medium py-2 disabled:opacity-40">{t("nickname.join")}</button>
      </form>
    </main>
  );
}

export default function App() {
  const { t, i18n } = useTranslation();
  const [session, setSession] = useState(loadSession);
  const [roomKey, go] = useRoute();
  useEffect(() => { document.title = t("app.name"); }, [t, i18n.language]);
  if (!session) return <NicknameGate onDone={setSession} />;

  return (
    <div className="h-full flex text-zinc-100">
      <aside className={`${roomKey ? "hidden md:flex" : "flex"} w-full md:w-80 shrink-0 flex-col border-r border-zinc-900 bg-zinc-950`}>
        <header className="flex items-center justify-between px-4 h-14 border-b border-zinc-900">
          <span className="font-semibold">{t("app.name")}</span>
          <select aria-label={t("language.label")} value={i18n.language} onChange={(e) => i18n.changeLanguage(e.target.value)}
            className="bg-zinc-900 text-sm rounded px-2 py-1 border border-zinc-800">
            {Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </header>
        <Lobby active={roomKey} onOpen={(k) => go(roomPath(k))} />
        <footer className="px-4 h-12 flex items-center justify-between border-t border-zinc-900 text-sm text-zinc-400">
          <span className="truncate">{session.nickname}</span>
          <button className="hover:text-zinc-100" onClick={() => { saveSession(null); setSession(null); go(null); }}>{t("nickname.change")}</button>
        </footer>
      </aside>
      <main className={`${roomKey ? "flex" : "hidden md:flex"} flex-1 min-w-0 flex-col bg-zinc-950`}>
        {roomKey ? <RoomView key={roomKey} roomKey={roomKey} session={session} onBack={() => go(null)} />
          : <div className="m-auto text-center px-6 text-zinc-500 max-w-sm"><p className="text-zinc-300">{t("lobby.empty")}</p><p className="mt-2 text-sm">{t("lobby.emptyHint")}</p></div>}
      </main>
    </div>
  );
}
