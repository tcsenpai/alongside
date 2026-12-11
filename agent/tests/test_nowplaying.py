import json

import pytest

from commoncinema_agent.nowplaying import NowPlayingEvent, classify, detect
from commoncinema_agent.nowplaying import linux, macos, windows
from commoncinema_agent.nowplaying.fake import FakeSource


@pytest.mark.parametrize("app,artist,kind", [
    ("com.spotify.client", None, "music"),
    ("com.apple.Music", None, "music"),
    ("org.videolan.vlc", None, "video"),
    ("io.mpv", None, "video"),
    ("fm.overcast.overcast", None, "podcast"),
    ("net.imput.helium", None, "unknown"),      # browser, no artist
    ("net.imput.helium", "Queen", "music"),     # browser with artist
    ("", None, "unknown"),                      # boundary: empty
])
def test_classify(app, artist, kind):
    assert classify(app, artist) == kind


def line(**payload):
    return json.dumps({"type": "data", "payload": payload})


def test_macos_parse_playing():
    ev = macos.parse_adapter_line(line(title="Comedy Match", bundleIdentifier="net.imput.helium",
                                       playing=True, duration=5133.0, elapsedTime=4455.1))
    assert (ev.title, ev.state, ev.source_app, ev.kind) == ("Comedy Match", "playing", "net.imput.helium", "unknown")
    assert ev.duration_sec == 5133.0 and ev.position_sec == 4455.1


def test_macos_parse_paused_and_empty_strings_become_none():
    ev = macos.parse_adapter_line(line(title="X", artist="", bundleIdentifier="a", playing=False))
    assert ev.state == "paused" and ev.artist is None


@pytest.mark.parametrize("bad", ["", "not json", "{}", json.dumps({"payload": {}}), "[1,2]"])
def test_macos_parse_rejects(bad):
    assert macos.parse_adapter_line(bad) is None


def test_macos_requires_adapter_paths(monkeypatch):
    monkeypatch.delenv("CC_MR_ADAPTER_SCRIPT", raising=False)
    monkeypatch.delenv("CC_MR_ADAPTER_FRAMEWORK", raising=False)
    with pytest.raises(RuntimeError):
        macos.MacOSSource()


def test_linux_to_event():
    ev = linux.to_event("firefox", {"xesam:title": "T", "xesam:artist": ["A", "B"], "mpris:length": 2_000_000,
                                    "xesam:url": "https://x"}, "Playing", 1_000_000)
    assert (ev.artist, ev.duration_sec, ev.position_sec, ev.state, ev.url) == ("A", 2.0, 1.0, "playing", "https://x")


def test_linux_to_event_missing_fields_and_unknown_status():
    ev = linux.to_event("p", {}, "Weird")
    assert ev.title is None and ev.artist is None and ev.duration_sec is None and ev.state == "stopped"


def test_windows_to_event():
    ev = windows.to_event("Spotify.exe", "Song", "Band", "", 4, 10.0, 200.0)
    assert (ev.state, ev.kind, ev.album) == ("playing", "music", None)
    assert windows.to_event("x", "t", "", "", 5).state == "paused"
    assert windows.to_event("x", "t", "", "", 99).state == "stopped"


async def test_fake_source_preserves_order():
    evs = [NowPlayingEvent(title=str(i), source_app="a", state="playing") for i in range(3)]
    got = [e.title async for e in FakeSource(evs).events()]
    assert got == ["0", "1", "2"]


def test_detect_fake_env(monkeypatch):
    monkeypatch.setenv("CC_SOURCE", "fake")
    assert isinstance(detect(), FakeSource)


def test_detect_dispatch_by_platform(monkeypatch):
    monkeypatch.delenv("CC_SOURCE", raising=False)
    assert type(detect("linux")).__name__ == "LinuxSource"
    assert type(detect("win32")).__name__ == "WindowsSource"
    with pytest.raises(RuntimeError, match="adapter"):
        detect("darwin")          # constructed, but paths not configured
    with pytest.raises(RuntimeError, match="unsupported"):
        detect("plan9")
