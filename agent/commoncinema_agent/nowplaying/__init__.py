"""One entry point for every OS: `detect()` returns the right NowPlayingSource."""
import os
import sys

from .base import Kind, NowPlayingEvent, NowPlayingSource, State, classify

__all__ = ["Kind", "NowPlayingEvent", "NowPlayingSource", "State", "classify", "detect"]


def detect(platform: str | None = None) -> NowPlayingSource:
    """Pick the adapter from sys.platform; imports only that OS module (lazy).
    CC_SOURCE=fake forces the scripted source (dev/CI)."""
    if os.environ.get("CC_SOURCE") == "fake":
        from .fake import FakeSource
        return FakeSource([])
    p = platform or sys.platform
    if p == "darwin":
        from .macos import MacOSSource
        return MacOSSource()
    if p.startswith("linux"):
        from .linux import LinuxSource
        return LinuxSource()
    if p in ("win32", "cygwin"):
        from .windows import WindowsSource
        return WindowsSource()
    raise RuntimeError(f"unsupported platform: {p}")
