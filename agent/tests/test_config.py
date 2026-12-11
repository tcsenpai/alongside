import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from alongside_agent import config
from alongside_agent.config import Config, check_server_url, origin
from alongside_agent.tray import startup_notice, web_url


def test_origin_normalises():
    assert origin("http://Localhost:8000/x") == "http://localhost:8000"
    assert origin("https://a.example:443/") == "https://a.example"
    assert origin("http://[::1]:80") == "http://[::1]"


def test_legacy_token_migrates_to_current_server_origin(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"server_url": "https://x.example/app", "token": "old", "consented": True}))
    c = Config.load(p)
    assert c.token_for("https://x.example") == "old" and c.token_for("https://other.example") == ""
    c.save(p)
    assert "\"token\"" not in p.read_text() and Config.load(p).token_for("https://x.example") == "old"


def test_changing_server_url_does_not_reuse_token():
    c = Config(server_url="https://a.example", tokens={"https://a.example": "ta"})
    c.server_url = "https://b.example"
    assert c.token_for(c.server_url) == ""


@pytest.mark.parametrize("url,insecure,ok", [
    ("https://remote.example", False, True),
    ("http://localhost:8000", False, True),
    ("http://127.0.0.1:8000", False, True),
    ("http://[::1]:8000", False, True),
    ("http://192.168.1.5:8000", False, False),
    ("http://remote.example", False, False),
    ("http://localhost.evil.example", False, False),
    ("http://192.168.1.5:8000", True, True),
    ("ftp://localhost", True, False),
])
def test_check_server_url(url, insecure, ok):
    if ok:
        check_server_url(url, insecure)
    else:
        with pytest.raises(ValueError):
            check_server_url(url, insecure)


def test_save_is_atomic_and_private_from_creation(tmp_path, monkeypatch):
    p, seen = tmp_path / "d" / "agent.json", {}
    real = os.replace
    def spy(src, dst):
        seen["mode"] = stat.S_IMODE(os.stat(src).st_mode); seen["dst_exists"] = Path(dst).exists()
        real(src, dst)
    monkeypatch.setattr(config.os, "replace", spy)
    old = os.umask(0)                                    # a plain write_text would now create 0644
    try:
        Config(tokens={"http://localhost": "secret"}).save(p)
    finally:
        os.umask(old)
    if sys.platform != "win32":                          # Windows has no POSIX mode bits; ACLs apply instead
        assert seen["mode"] == 0o600 and stat.S_IMODE(p.stat().st_mode) == 0o600
    assert not list(p.parent.glob("*.tmp")) and json.loads(p.read_text())["tokens"] == {"http://localhost": "secret"}


@pytest.mark.parametrize("junk", ["{not json", "", "[1, 2]"])
def test_corrupt_config_is_set_aside_not_fatal(tmp_path, junk):
    p = tmp_path / "agent.json"
    p.write_text(junk)
    c = Config.load(p)
    assert c == Config() and not p.exists() and (tmp_path / "agent.json.bad").read_text() == junk


def test_startup_notice_only_when_sharing_resumes():
    s = {"on": "Sharing is on", "off": "Sharing is off"}
    assert startup_notice(Config(sharing=True, consented=True), s) == "Sharing is on"
    assert startup_notice(Config(), s) is None


def _main(tmp_path, *args):
    env = {**os.environ, "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg"), "APPDATA": str(tmp_path), "CC_SOURCE": "fake"}
    agent_dir = Path(__file__).parents[1]
    return subprocess.run([sys.executable, "-m", "alongside_agent", "--consent", *args], cwd=agent_dir, env=env,
                          capture_output=True, text=True, timeout=30)


def test_cli_refuses_plain_http_to_lan_without_insecure(tmp_path):
    r = _main(tmp_path, "--server", "http://192.168.1.5:8000")
    assert r.returncode != 0 and "--insecure" in r.stderr


def test_cli_insecure_flag_allows_and_persists(tmp_path):
    r = _main(tmp_path, "--server", "http://192.168.1.5:8000", "--insecure")
    assert r.returncode == 0, r.stderr
    saved = next(tmp_path.rglob("agent.json"))
    assert json.loads(saved.read_text())["allow_insecure"] is True


def test_open_link_carries_the_token_of_this_server_only():
    cfg = Config(server_url="http://192.168.1.4:8470")
    assert web_url(cfg) == "http://192.168.1.4:8470"                        # no session yet: plain link, the web asks for a nickname
    cfg.set_token("http://192.168.1.4:8470", "tok_A-1")
    assert web_url(cfg) == "http://192.168.1.4:8470/#t=tok_A-1"             # fragment, so the server never sees it
    cfg.server_url = "http://192.168.1.4:8470/"
    assert web_url(cfg) == "http://192.168.1.4:8470/#t=tok_A-1"             # trailing slash does not double up
    cfg.server_url = "https://other.example"
    assert web_url(cfg) == "https://other.example"                          # a token issued by another origin is never leaked to this one
