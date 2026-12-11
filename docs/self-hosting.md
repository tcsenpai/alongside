# Self-hosting

Run your own CommonCinema instance. Anyone can point their agent at it.

## Requirements
Docker with Compose. A reverse proxy with HTTPS (Caddy, nginx, Cloudflare Tunnel) if you expose it to the internet. The app needs WebSocket support on `/ws/`.

## Steps
1. `cp .env.example .env`
2. Get a free API key at https://www.themoviedb.org/settings/api and set `TMDB_API_KEY`. Without it rooms still work, matched by raw title only.
3. Set `CC_CONTACT_URL` to your instance or repo URL (sent to MusicBrainz in the User-Agent, as their policy asks).
4. `docker compose up -d`. Data lives in the `cc-data` volume (SQLite).

## Pointing agents at your server
Set `server_url` in the agent config (`agent.json`, see docs/agent.md) or run `commoncinema-agent --server https://your.host`.

## Backups and limits
Back up the `cc-data` volume. The server is a single process with in-memory presence by design; scale vertically first.
Messages are limited to 500 characters and 5 per 10 seconds per user.
