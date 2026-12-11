# Desktop agent

A tray app that reads what you play and, if you allow it, shares the title/artist with a CommonCinema server.

## Install (from source for now)
```sh
cd agent && uv sync
uv run python -m commoncinema_agent.tray          # tray app
uv run python -m commoncinema_agent --consent     # headless runner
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
`agent.json` in your OS config folder (macOS `~/Library/Application Support/commoncinema/`, Linux `~/.config/commoncinema/`, Windows `%APPDATA%\commoncinema\`):
`server_url`, `nickname`, `deny_apps` (list of app id fragments that are never shared).
