# Privacy

- Sharing is **off** until you switch it on (tray: "Share what I play"). You can switch it off at any moment; your presence disappears from rooms right away.
- Only media metadata is sent: title, artist, album, source app id, kind, duration, playback position and the time the event was observed. Never window titles, URLs, screenshots or anything else.
- The "stopped" event sent when you pause, quit or switch to a denied app only repeats what you were already sharing: nothing from the paused, denied or unconsented app ever leaves the machine.
- If sharing was left on from last time, the tray tells you at startup.
- `deny_apps` in the agent config blocks apps you never want shared.
- The server stores a nickname, a hashed session token and the chat messages you write. No email, no IP logs by the app itself (your reverse proxy may log).
- An instance operator can read chat messages. Pick an instance you trust, or run your own.
- Live rooms and room history (the last 50 messages, with nicknames) are visible to anyone who has a nickname on that instance: reads require a session token, but getting one only takes a nickname, so treat them as semi-public.
- When a title cannot be matched to a known film, show or song, the room is named with the raw text the player reported, and that text is shown to everyone who can see the room.
- Rooms that stay empty and unused are deleted after 7 days; cached title lookups after 30 days. Chat history is kept.
