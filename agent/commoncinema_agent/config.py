"""Agent config on disk. Sharing is OFF until the user consents explicitly."""
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_SERVER = "http://localhost:8000"


def config_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "commoncinema" / "agent.json"


@dataclass
class Config:
    server_url: str = DEFAULT_SERVER
    nickname: str = ""
    token: str = ""
    consented: bool = False      # explicit first-run consent
    sharing: bool = False        # tray toggle ("pause sharing")
    deny_apps: list[str] = field(default_factory=list)   # substrings of app ids never shared

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        p = path or config_path()
        if not p.exists():
            return cls()
        data = json.loads(p.read_text())
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    def save(self, path: Path | None = None) -> None:
        p = path or config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), indent=2))
        p.chmod(0o600)   # holds the session token
