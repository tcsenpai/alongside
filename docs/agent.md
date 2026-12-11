# Desktop agent

A tray app that reads what you play and, if you allow it, shares the title/artist with a Alongside server.

## Install (from source for now)
```sh
cd agent && uv sync
uv run python -m alongside_agent.tray          # tray app
uv run python -m alongside_agent --consent     # headless runner
```

### macOS
macOS blocks direct access to Now Playing, so the agent uses the open-source `mediaremote-adapter` (BSD-3-Clause), run through the system `perl`. Build it once:
```sh
agent/scripts/build-mediaremote-adapter.sh      # needs git, cmake, Xcode command line tools
```
### Linux
Works with any MPRIS player (Spotify, mpv with mpris, Firefox, Chromium, VLC...). Needs a D-Bus session bus.
### Windows
Uses the system media transport controls. Implemented but not yet tested on real hardware.

## Config
`agent.json` in your OS config folder (macOS `~/Library/Application Support/alongside/`, Linux `~/.config/alongside/`, Windows `%APPDATA%\alongside\`):
`server_url`, `nickname`, `deny_apps` (list of app id fragments that are never shared), `allow_insecure`, and `tokens` (written by the agent: one session token per server origin, never sent to any other origin; an old single `token` is migrated to the current `server_url` on first load). The file is written atomically with mode 0600. An unreadable file is moved to `agent.json.bad` and defaults are used.

### Plain http
The agent refuses `http://` for any host except `localhost`/loopback, because the session token travels in every request. For a server on a private network without TLS, opt in explicitly:
```sh
uv run python -m alongside_agent --server http://192.168.1.5:8000 --insecure --consent
scripts/install-launchd.sh http://192.168.1.5:8000 --insecure     # macOS login item
```
This sets `allow_insecure: true` in the config; the token is then readable by anyone on that network.

### Behaviour notes
- Each event sent carries `ts` (epoch milliseconds, when it was observed) so the server can drop stale ones. The periodic heartbeat advances the position only while playing.
- Quit (and a stopped source) sends a "stopped" event built from the last thing actually shared, retried up to 3 times.
- macOS: if the adapter process dies, the agent leaves the room, then restarts it (1 s, doubling to 30 s) and logs it.
- Linux: with several MPRIS players, the one playing wins, else the most recently changed; players that start or exit later are picked up (D-Bus wiring untested outside Linux).
- "Open Alongside" in the tray opens the web app as the same user as the agent: the link is `<server>/#t=<session token>`. The part after `#` never goes to the server, and the web app removes it from the address bar right away. This is what lets the web offer to follow your track change and stamp your messages with your playback position. Treat that link like a password: do not paste it anywhere. Opening the web app by hand gives you a separate nickname session that is not linked to the agent.
- "Settings…" in the tray opens a small page in your browser to change the server, the nickname, the plain-http opt-in and the list of apps that are never shared. The page is served by the agent itself on `127.0.0.1` only, behind a random one-time address, and refuses requests from other sites. A new nickname is also renamed on the server. Changing the server or the http opt-in restarts the agent and leaves sharing off, because your consent was for the old server: turn it on again from the tray.
- If sharing was left on, the tray says "Sharing is on" at startup. If the source stops for good, the tray switches sharing off.
