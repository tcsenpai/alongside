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


def diff_line(payload, diff=True):
    return json.dumps({"type": "data", "diff": diff, "payload": payload})


def test_macos_stream_merges_partial_updates():
    st = macos.StreamState()
    first = st.feed(diff_line({"title": "A", "bundleIdentifier": "b", "playing": True, "elapsedTime": 10.0,
                               "playbackRate": 1, "timestamp": "2026-01-01T00:00:00Z"}, diff=False))
    assert first.title == "A" and first.state == "playing"
    paused = st.feed(diff_line({"playing": False}))                 # partial: only state changed
    assert paused.title == "A" and paused.state == "paused" and paused.source_app == "b"
    renamed = st.feed(diff_line({"title": "B", "artist": "X"}))
    assert (renamed.title, renamed.artist) == ("B", "X")
    cleared = st.feed(diff_line({"artist": None}))                  # null removes the key
    assert cleared.artist is None and cleared.title == "B"
    full = st.feed(diff_line({"title": "C", "bundleIdentifier": "z", "playing": True}, diff=False))
    assert (full.title, full.source_app) == ("C", "z")              # full payload replaces everything


def test_macos_position_advances_with_rate():
    from datetime import datetime, timezone
    p = {"title": "t", "bundleIdentifier": "b", "elapsedTime": 100.0, "playbackRate": 1, "timestamp": "2026-01-01T00:00:00Z"}
    now = datetime(2026, 1, 1, 0, 0, 30, tzinfo=timezone.utc)
    assert macos.to_event(p, now).position_sec == 130.0
    assert macos.to_event({**p, "playbackRate": 0}, now).position_sec == 100.0   # paused: frozen
    assert macos.to_event({**p, "timestamp": "garbage"}, now).position_sec == 100.0
    assert macos.to_event({k: v for k, v in p.items() if k != "elapsedTime"}, now).position_sec is None


def test_macos_requires_adapter_paths(monkeypatch, tmp_path):
    monkeypatch.delenv("CC_MR_ADAPTER_SCRIPT", raising=False)
    monkeypatch.delenv("CC_MR_ADAPTER_FRAMEWORK", raising=False)
    monkeypatch.setattr(macos, "ADAPTER_DIR", tmp_path / "missing")
    with pytest.raises(RuntimeError, match="build-mediaremote-adapter"):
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


def test_agent_strings_cover_all_languages_and_substitute():
    from commoncinema_agent import i18n
    for code in ("en", "it", "es"):
        s = i18n.load(code)
        assert {"share", "open", "quit", "on", "off", "consent"} <= s.keys()
        assert "https://x.test" in i18n.t(s, "consent", server="https://x.test") and "{{" not in i18n.t(s, "consent", server="u")
    assert i18n.lang() in ("en", "it", "es")
