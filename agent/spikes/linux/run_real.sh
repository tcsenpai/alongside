#!/bin/sh
# Verifies the real LinuxSource adapter against the fake MPRIS player (run from agent/ dir).
exec dbus-run-session -- sh -c '
  uv run --quiet --with dbus-next python spikes/linux/fake_player.py & sleep 1.5
  uv run --quiet python -c "
import asyncio
from commoncinema_agent.nowplaying import detect
async def main():
    n = 0
    async for ev in detect().events():
        print(ev); n += 1
        if n == 2: break
asyncio.run(asyncio.wait_for(main(), 10))
"; wait'
