"""Agent config on disk. Sharing is OFF until the user consents explicitly."""
import ipaddress
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_SERVER = "http://localhost:8000"
log = logging.getLogger("alongside.config")


def config_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "alongside" / "agent.json"


def origin(url: str) -> str:
    """scheme://host[:port] with default ports dropped: the key a session token is bound to."""
    u = urlsplit(url)
    host = u.hostname or ""
    host = f"[{host}]" if ":" in host else host
    default = {"http": 80, "https": 443}.get(u.scheme)
    return f"{u.scheme}://{host}" + (f":{u.port}" if u.port and u.port != default else "")


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def check_server_url(url: str, allow_insecure: bool = False) -> None:
    """The token travels in every request: refuse plain http to anything but this machine unless opted in."""
    u = urlsplit(url)
    if u.scheme == "https" or (u.scheme == "http" and (allow_insecure or _loopback(u.hostname))):
        return
    raise ValueError(f"refusing {url}: use https://, or pass --insecure (config allow_insecure) to allow plain http to a non-local host")


@dataclass
class Config:
    server_url: str = DEFAULT_SERVER
    nickname: str = ""
    tokens: dict[str, str] = field(default_factory=dict)   # server origin -> session token issued by that origin
    allow_insecure: bool = False
    consented: bool = False      # explicit first-run consent
    sharing: bool = False        # tray toggle ("pause sharing")
    deny_apps: list[str] = field(default_factory=list)   # substrings of app ids never shared

    def token_for(self, url: str) -> str:
        return self.tokens.get(origin(url), "")

    def set_token(self, url: str, token: str) -> None:
        if token:
            self.tokens[origin(url)] = token
        else:
            self.tokens.pop(origin(url), None)

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        p = path or config_path()
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text())
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except ValueError as e:      # JSONDecodeError is a ValueError: keep the evidence, start clean
            bad = p.with_name(p.name + ".bad")
            os.replace(p, bad)
            log.warning("unreadable config (%s) moved to %s, using defaults", e, bad)
            return cls()
        cfg = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        if not isinstance(cfg.tokens, dict):
            cfg.tokens = {}
        legacy = data.get("token")   # pre-origin configs: that token was issued by the server_url of the time
        if isinstance(legacy, str) and legacy:
            cfg.tokens.setdefault(origin(cfg.server_url), legacy)
        return cfg

    def save(self, path: Path | None = None) -> None:
        p = path or config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.unlink(missing_ok=True)   # O_EXCL below so a stale file can never keep looser permissions
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # holds session tokens: never world-readable, not even briefly
        with os.fdopen(fd, "w") as f:
            json.dump(asdict(self), f, indent=2)
        os.replace(tmp, p)
