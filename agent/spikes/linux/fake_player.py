"""Fake MPRIS player on the session bus (stands in for a real player when none is playable)."""
import asyncio
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface, dbus_property, PropertyAccess
from dbus_next import Variant

class Player(ServiceInterface):
    def __init__(self):
        super().__init__("org.mpris.MediaPlayer2.Player")
        self._meta = {"xesam:title": Variant("s", "Breaking Bad S01E02"), "xesam:artist": Variant("as", ["AMC"]),
                      "mpris:length": Variant("x", 2_700_000_000)}
        self._status = "Playing"
    @dbus_property(access=PropertyAccess.READ)
    def Metadata(self) -> "a{sv}": return self._meta
    @dbus_property(access=PropertyAccess.READ)
    def PlaybackStatus(self) -> "s": return self._status
    @dbus_property(access=PropertyAccess.READ)
    def Position(self) -> "x": return 123_000_000
    def change(self, title):
        self._meta = {**self._meta, "xesam:title": Variant("s", title)}
        self.emit_properties_changed({"Metadata": self._meta})

class Root(ServiceInterface):
    def __init__(self): super().__init__("org.mpris.MediaPlayer2")
    @dbus_property(access=PropertyAccess.READ)
    def Identity(self) -> "s": return "FakePlayer"

async def main():
    bus = await MessageBus().connect()
    p = Player(); bus.export("/org/mpris/MediaPlayer2", Root()); bus.export("/org/mpris/MediaPlayer2", p)
    await bus.request_name("org.mpris.MediaPlayer2.fake")
    await asyncio.sleep(2); p.change("Dune: Part Two")   # simulate track change
    await asyncio.sleep(6)

asyncio.run(main())
