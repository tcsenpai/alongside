#!/bin/sh
# Runs fake player + reader inside a private session bus.
exec dbus-run-session -- sh -c 'uv run --quiet --with dbus-next python fake_player.py & sleep 1.5; uv run --quiet --with dbus-next python mpris_read.py; wait'
