"""Settings page for the tray. A tiny local web form (no GUI toolkit, same on macOS, Linux and Windows).

It listens on 127.0.0.1 only, the URL carries a random secret, and every request must come from that exact host:port. The Host and Origin
checks stop a web page you happen to visit from reading or changing the agent through DNS rebinding or a cross-site form post.
"""
import html
import logging
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlsplit

import httpx

from . import i18n
from .config import Config, check_server_url

log = logging.getLogger("alongside.settings")
MAX_BODY = 4096
FIELDS = ("server_url", "nickname", "allow_insecure", "deny_apps")


def parse_deny(raw: str) -> list[str]:
    """One app id fragment per line or comma separated; empty entries are dropped (an empty fragment would match every app)."""
    return [x.strip() for x in raw.replace(",", "\n").splitlines() if x.strip()][:50]


def validate(form: dict[str, str], s: dict) -> tuple[dict, dict[str, str]]:
    """Returns (clean values, errors by field). Nothing is applied here."""
    errors: dict[str, str] = {}
    insecure = form.get("allow_insecure") == "on"
    url = form.get("server_url", "").strip().rstrip("/")
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment or u.path:
        errors["server_url"] = s["errUrl"]
    else:
        try:
            check_server_url(url, insecure)
        except ValueError:
            errors["server_url"] = s["errHttp"]
    nick = "".join(ch for ch in form.get("nickname", "") if ch.isprintable()).strip()
    if not 1 <= len(nick) <= 24:
        errors["nickname"] = s["errNick"]
    deny = parse_deny(form.get("deny_apps", ""))
    if any(len(d) > 100 for d in deny):
        errors["deny_apps"] = s["errDeny"]
    return {"server_url": url, "nickname": nick, "allow_insecure": insecure, "deny_apps": deny}, errors


def rename_on_server(cfg: Config, client: httpx.Client | None = None) -> bool:
    """Same user, new name. No session yet means nothing to rename: the nickname is used when one is created."""
    token = cfg.token_for(cfg.server_url)
    if not token:
        return False
    try:
        with (client or httpx.Client(timeout=10)) as c:
            c.patch(f"{cfg.server_url.rstrip('/')}/api/me", json={"nickname": cfg.nickname}, headers={"Authorization": f"Bearer {token}"}).raise_for_status()
        return True
    except httpx.HTTPError:
        log.warning("could not rename on the server", exc_info=True)
        return False


def changed(cfg: Config, values: dict) -> set[str]:
    return {k for k in FIELDS if getattr(cfg, k) != values[k]}


def actions_for(diff: set[str]) -> set[str]:
    """What a saved change needs: re-evaluate the player now, rename on the server, or restart (a new server means a new session
    under the new nickname, so a rename request would be wasted)."""
    out: set[str] = set()
    if "deny_apps" in diff:
        out.add("wake")
    if diff & {"server_url", "allow_insecure"}:
        out.add("restart")
    elif "nickname" in diff:
        out.add("rename")
    return out


_CSS = """:root{color-scheme:dark}body{margin:0;background:#0a0a0e;color:#f0f0f6;font:15px/1.5 system-ui,sans-serif}
main{max-width:32rem;margin:0 auto;padding:2rem 1.25rem}h1{font-size:1.25rem;margin:0 0 1.5rem}
label{display:block;font-weight:600;margin:1.25rem 0 .35rem}input[type=text],textarea{width:100%;box-sizing:border-box;min-height:2.75rem;padding:.6rem .75rem;
background:#111117;color:inherit;border:1px solid #2a2a36;border-radius:.5rem;font:inherit}input:focus,textarea:focus{outline:none;border-color:#f59e0b}
.row{display:flex;gap:.6rem;align-items:center;margin-top:1.25rem}.row label{margin:0;font-weight:400}.hint{color:#9494a6;font-size:.85rem;margin:.3rem 0 0}
.err{color:#f59e0b;font-size:.9rem;margin:.3rem 0 0}.ok{background:#f59e0b1a;border:1px solid #f59e0b4d;border-radius:.5rem;padding:.7rem .9rem;margin-bottom:1rem}
button{margin-top:1.75rem;min-height:2.75rem;padding:0 1.5rem;background:#f59e0b;color:#1a1100;border:0;border-radius:.5rem;font:inherit;font-weight:700;cursor:pointer}"""


def render(values: dict, s: dict, errors: dict[str, str] | None = None, notice: str = "") -> str:
    e, errors = html.escape, errors or {}
    def err(k): return f'<p class="err" role="alert">{e(errors[k])}</p>' if k in errors else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(s['settingsTitle'])}</title><style>{_CSS}</style></head><body><main><h1>{e(s['settingsTitle'])}</h1>
{f'<div class="ok" role="status">{e(notice)}</div>' if notice else ''}
<form method="post">
<label for="server_url">{e(s['settingsServer'])}</label><input id="server_url" name="server_url" type="text" inputmode="url" autocomplete="off" value="{e(values['server_url'])}">{err('server_url')}
<div class="row"><input id="allow_insecure" name="allow_insecure" type="checkbox" {'checked' if values['allow_insecure'] else ''}><label for="allow_insecure">{e(s['settingsInsecure'])}</label></div>
<label for="nickname">{e(s['settingsNickname'])}</label><input id="nickname" name="nickname" type="text" maxlength="24" autocomplete="off" value="{e(values['nickname'])}">{err('nickname')}
<label for="deny_apps">{e(s['settingsDeny'])}</label><textarea id="deny_apps" name="deny_apps" rows="4">{e(chr(10).join(values['deny_apps']))}</textarea>
<p class="hint">{e(s['settingsDenyHint'])}</p>{err('deny_apps')}
<button>{e(s['settingsSave'])}</button></form></main></body></html>"""


class SettingsServer:
    """`on_saved(changed_fields)` runs after the config is written (rename on the server, restart for a new server, ...)."""

    def __init__(self, cfg: Config, s: dict, on_saved: Callable[[set[str]], None]):
        self.cfg, self.s, self.on_saved = cfg, s, on_saved
        self.secret = secrets.token_urlsafe(16)
        self._srv: ThreadingHTTPServer | None = None
        self._lock = threading.Lock()

    @property
    def port(self) -> int:
        return self._srv.server_address[1]

    def url(self) -> str:
        """Starts listening on first use; the same page URL is reused afterwards."""
        with self._lock:
            if self._srv is None:
                self._srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
                threading.Thread(target=self._srv.serve_forever, daemon=True, name="settings").start()
            return f"http://127.0.0.1:{self.port}/{self.secret}"

    def close(self) -> None:
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()

    def _handler(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a): pass   # the secret is in the path: keep it out of any log

            def _send(self, code: int, body: str = "", ctype: str = "text/html; charset=utf-8") -> None:
                data = body.encode()
                self.send_response(code)
                for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"), ("X-Frame-Options", "DENY"),
                             ("Referrer-Policy", "same-origin"),
                             ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'")):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _refusal(self) -> str | None:
                """Why this request is refused, or None. Host stops DNS rebinding. Origin is checked on POST only: that is where a web page
                you visit could change settings, while a browser (or an extension in it) may add an Origin to a plain page open."""
                p = outer.port
                if self.headers.get("Host") not in (f"127.0.0.1:{p}", f"localhost:{p}"):
                    return "host"
                if self.command == "POST" and self.headers.get("Origin") not in (None, f"http://127.0.0.1:{p}", f"http://localhost:{p}"):
                    return "origin"
                return None

            def _deny(self, why: str) -> None:
                log.warning("settings request refused: %s (host=%r origin=%r)", why, self.headers.get("Host"), self.headers.get("Origin"))
                self._send(403, f"forbidden: {why}", "text/plain")

            def _values(self) -> dict:
                c = outer.cfg
                return {"server_url": c.server_url, "nickname": c.nickname, "allow_insecure": c.allow_insecure, "deny_apps": list(c.deny_apps)}

            def do_GET(self):
                if why := self._refusal():
                    return self._deny(why)
                if self.path != f"/{outer.secret}":
                    return self._send(404, "not found", "text/plain")
                self._send(200, render(self._values(), outer.s))

            def do_POST(self):
                if why := self._refusal():
                    return self._deny(why)
                if self.path != f"/{outer.secret}":
                    return self._send(404, "not found", "text/plain")
                n = self.headers.get("Content-Length", "")
                if not n.isdigit() or int(n) > MAX_BODY:
                    return self._send(413, "too large", "text/plain")
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(n)).decode("utf-8", "replace")).items()}
                values, errors = validate(form, outer.s)
                if errors:
                    return self._send(422, render(values, outer.s, errors))
                diff = changed(outer.cfg, values)
                for k in diff:
                    setattr(outer.cfg, k, values[k])
                if diff:
                    outer.cfg.save()
                restart = bool(diff & {"server_url", "allow_insecure"})
                self._send(200, render(values, outer.s, notice=outer.s["settingsRestart" if restart else "settingsSaved"]))
                if diff:
                    outer.on_saved(diff)

        return H
