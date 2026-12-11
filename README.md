# CommonCinema

Watch alone. Talk together.

CommonCinema puts you in a chat room with the other people who are watching or listening to the same thing right now.
A small desktop agent reads your OS "Now Playing", and only if you switch sharing on, tells a CommonCinema server
the title (and artist) of what you play. The server maps it to a room (a movie, a series episode, a song) and you chat in the browser.

> Status: early MVP. macOS and Linux are tested; Windows is implemented but **unverified**.

## How it works

```
 desktop agent (Python, tray)  ──title/artist──►  server (FastAPI + SQLite)  ◄──►  web app (React)
 macOS / Linux / Windows                           TMDB + MusicBrainz matching       rooms, chat, spoilers
```

- Rooms are per title; series get one room per episode. Unknown titles still get a room (raw match).
- Spoilers: wrap text in `||double bars||` or use the Spoiler button. Messages carry the sender's playback position.
- UI languages: English, Italiano, Español.

## Run a server (self-hosting)

```sh
cp .env.example .env     # add a free TMDB API key (optional but recommended)
docker compose up -d     # http://localhost:8000
```

Details in [docs/self-hosting.md](docs/self-hosting.md).

## Run the agent

See [docs/agent.md](docs/agent.md). Sharing is **off by default**; read [docs/privacy.md](docs/privacy.md).

## Develop

```sh
cd server && uv run pytest        # API, matching
cd agent  && uv run pytest        # Now Playing layer, sender, privacy
cd web    && bun test             # spoilers + i18n parity (bun run build to bundle)
```

## Ideas under study (not in the MVP)

Synced playback without hosting any media, spoiler filtering by playback position, private rooms, instance federation, a browser extension for richer metadata.
