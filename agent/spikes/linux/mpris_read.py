"""Linux Now Playing source spike: read + subscribe to MPRIS players via D-Bus."""
import asyncio
from dbus_next.aio import MessageBus

PFX = "org.mpris.MediaPlayer2."

def norm(name, meta, status):
    artist = meta.get("xesam:artist"); artist = artist.value[0] if artist and artist.value else None
    return {"sourceApp": name[len(PFX):], "title": meta["xesam:title"].value if "xesam:title" in meta else None,
            "artist": artist, "state": status}

async def main(seconds=6):
    bus = await MessageBus().connect()
    iface = (await bus.introspect("org.freedesktop.DBus", "/org/freedesktop/DBus"))
    dbus = bus.get_proxy_object("org.freedesktop.DBus", "/org/freedesktop/DBus", iface).get_interface("org.freedesktop.DBus")
    players = [n for n in await dbus.call_list_names() if n.startswith(PFX)]
    print("players:", players)
    for n in players:
        intro = await bus.introspect(n, "/org/mpris/MediaPlayer2")
        obj = bus.get_proxy_object(n, "/org/mpris/MediaPlayer2", intro)
        props = obj.get_interface("org.freedesktop.DBus.Properties")
        meta = await props.call_get("org.mpris.MediaPlayer2.Player", "Metadata")
        st = await props.call_get("org.mpris.MediaPlayer2.Player", "PlaybackStatus")
        print("initial:", norm(n, meta.value, st.value))
        def make(n):
            def on_change(iface_name, changed, _inv):
                if "Metadata" in changed: print("event  :", norm(n, changed["Metadata"].value, "?"))
            return on_change
        props.on_properties_changed(make(n))
    await asyncio.sleep(seconds)

asyncio.run(main())
