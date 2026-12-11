# Self-hosting

Run your own Alongside instance. Anyone can point their agent at it.

## Requirements
Docker with Compose. A reverse proxy with HTTPS (Caddy, nginx, Cloudflare Tunnel) if you expose it to the internet. The app needs WebSocket support on `/ws/`.

## Steps
1. `cp .env.example .env`
2. Get a free API key at https://www.themoviedb.org/settings/api and set `TMDB_API_KEY`. Without it rooms still work, matched by raw title only.
3. Set `CC_CONTACT_URL` to your instance or repo URL (sent to MusicBrainz in the User-Agent, as their policy asks).
4. `docker compose up -d`. Data lives in the `cc-data` volume (SQLite).

## Pointing agents at your server
Set `server_url` in the agent config (`agent.json`, see docs/agent.md) or run `alongside-agent --server https://your.host`.

## Behind a reverse proxy
Set `CC_TRUST_PROXY=1` in `.env` only if the proxy sets `X-Forwarded-For` and the app is not reachable directly: the first hop is then used as the client IP for rate limits. Otherwise every visitor looks like the proxy and shares one limit (or, if you trust it wrongly, anyone can spoof their IP).

## Backups and limits
Back up the `cc-data` volume. The server is a single process with in-memory presence by design; scale vertically first.
Messages are limited to 500 characters and 5 per 10 seconds per user (invalid frames count too), at most 3 open sockets per user, and 4 KB per WebSocket frame.
New sessions are limited to 10 per minute per client IP, now-playing updates to 6 per minute per user (HTTP 429 beyond that), JSON request bodies to 8 KB.
The container runs read-only with all capabilities dropped; only the `cc-data` volume is writable.
