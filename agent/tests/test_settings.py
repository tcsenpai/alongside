import http.client
import json

import pytest

from alongside_agent import i18n
from alongside_agent.config import Config
from alongside_agent.settings import SettingsServer, actions_for, parse_deny, validate

S = i18n.load("en")
OK = {"server_url": "https://a.example", "nickname": "ana", "deny_apps": ""}


def v(**kw): return validate({**OK, **kw}, S)


@pytest.mark.parametrize("nick,ok", [("", False), ("   ", False), ("a", True), ("x" * 24, True), ("x" * 25, False), ("a\x00b", True)])
def test_nickname_bounds(nick, ok):
    values, errors = v(nickname=nick)
    assert ("nickname" not in errors) is ok
    if nick == "a\x00b":
        assert values["nickname"] == "ab"          # non-printable characters are stripped, same as the server does


@pytest.mark.parametrize("url,insecure,ok", [
    ("https://a.example", False, True),
    ("https://a.example/", False, True),                 # trailing slash is normalised away
    ("http://localhost:8470", False, True),              # loopback is always fine
    ("http://192.168.1.4:8470", False, False),           # plain http to another host needs the checkbox
    ("http://192.168.1.4:8470", True, True),
    ("", False, False), ("ftp://a.example", False, False), ("a.example", False, False),
    ("https://a.example/sub", False, False),             # the web app lives at the root
    ("https://user:pw@a.example", False, False),         # credentials in the URL would be saved in clear
    ("https://a.example?x=1", False, False), ("https://a.example#t=1", False, False),
])
def test_server_url_rules(url, insecure, ok):
    values, errors = v(server_url=url, **({"allow_insecure": "on"} if insecure else {}))
    assert ("server_url" not in errors) is ok
    if ok:
        assert not values["server_url"].endswith("/")


def test_deny_list_parsing_drops_empty_entries_and_caps_length():
    assert parse_deny("spotify, \n\n tidal ,,") == ["spotify", "tidal"]
    assert parse_deny("") == [] and parse_deny(" , \n ") == []
    assert "deny_apps" not in v(deny_apps="x" * 100)[1]
    assert "deny_apps" in v(deny_apps="x" * 101)[1]


def test_what_a_change_needs():
    assert actions_for(set()) == set()
    assert actions_for({"deny_apps"}) == {"wake"}
    assert actions_for({"nickname"}) == {"rename"}
    assert actions_for({"server_url", "nickname"}) == {"restart"}      # a new server makes a rename pointless
    assert actions_for({"allow_insecure"}) == {"restart"}


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path)); monkeypatch.setattr("sys.platform", "linux")
    cfg = Config(server_url="https://a.example", nickname="ana", consented=True, sharing=True)
    seen: list[set] = []
    server = SettingsServer(cfg, S, seen.append)
    url = server.url()
    host, path = url.removeprefix("http://").split("/", 1)
    yield server, cfg, seen, host, "/" + path
    server.close()


def call(host, method, path, body="", headers=None):
    c = http.client.HTTPConnection(host, timeout=5)
    h = {"Host": host, **(headers or {})}
    if method == "POST":
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    c.request(method, path, body=body or None, headers=h)
    r = c.getresponse()
    return r.status, r.read().decode(), r


def test_page_is_served_only_on_the_secret_path_for_the_right_host(srv):
    server, _cfg, _seen, host, path = srv
    status, body, r = call(host, "GET", path)
    assert r.getheader("Referrer-Policy") == "same-origin"         # no-referrer would make browsers send Origin: null on the form's own POST, which is refused
    assert status == 200 and 'value="ana"' in body and r.getheader("Cache-Control") == "no-store" and "form-action 'self'" in r.getheader("Content-Security-Policy")
    assert call(host, "GET", "/")[0] == 404 and call(host, "GET", path + "x")[0] == 404          # secret is exact
    assert call(host, "GET", path, headers={"Host": "evil.example"})[0] == 403                       # DNS rebinding
    assert call(host, "GET", path, headers={"Host": host.replace("127.0.0.1", "localhost")})[0] == 200
    for origin in ("null", "chrome-extension://abc", f"http://{host}"):      # browsers and extensions may add one to a plain page open: that is not an attack
        assert call(host, "GET", path, headers={"Origin": origin})[0] == 200
    status, body, _r = call(host, "GET", path, headers={"Host": "evil.example"})
    assert status == 403 and "host" in body                                    # the refusal says why, so a real failure can be diagnosed


def test_cross_site_post_is_refused_and_changes_nothing(srv):
    _server, cfg, seen, host, path = srv
    status, _b, _r = call(host, "POST", path, "server_url=https%3A%2F%2Fa.example&nickname=evil", {"Origin": "https://evil.example"})
    assert status == 403 and cfg.nickname == "ana" and seen == []
    assert call(host, "POST", path, "server_url=https%3A%2F%2Fa.example&nickname=evil", {"Origin": "null"})[0] == 403      # privacy-stripped cross-site post
    assert call(host, "POST", path, "nickname=x", {"Host": "evil.example"})[0] == 403
    assert cfg.nickname == "ana"


def test_valid_save_updates_config_on_disk_and_reports_the_change(srv):
    _server, cfg, seen, host, path = srv
    body = "server_url=https%3A%2F%2Fa.example&nickname=bea&deny_apps=spotify%0Atidal"
    status, page, _r = call(host, "POST", path, body, {"Origin": f"http://{host}"})
    assert status == 200 and S["settingsSaved"] in page
    assert (cfg.nickname, cfg.deny_apps) == ("bea", ["spotify", "tidal"]) and seen == [{"nickname", "deny_apps"}]
    reloaded = Config.load()
    assert reloaded.nickname == "bea" and reloaded.deny_apps == ["spotify", "tidal"]             # really written, not just in memory


def test_server_change_says_it_restarts(srv):
    _server, cfg, seen, host, path = srv
    status, page, _r = call(host, "POST", path, "server_url=https%3A%2F%2Fb.example&nickname=ana")
    assert status == 200 and S["settingsRestart"] in page and seen == [{"server_url"}] and cfg.server_url == "https://b.example"


def test_invalid_input_is_rejected_with_the_errors_and_nothing_is_saved(srv):
    _server, cfg, seen, host, path = srv
    status, page, _r = call(host, "POST", path, "server_url=http%3A%2F%2F192.168.1.4%3A8470&nickname=")
    assert status == 422 and S["errHttp"] in page and S["errNick"] in page
    assert cfg.server_url == "https://a.example" and cfg.nickname == "ana" and seen == []


def test_saving_without_changes_triggers_nothing(srv):
    _server, _cfg, seen, host, path = srv
    assert call(host, "POST", path, "server_url=https%3A%2F%2Fa.example&nickname=ana")[0] == 200 and seen == []


def test_oversized_and_missing_length_bodies_are_refused(srv):
    _server, _cfg, seen, host, path = srv
    assert call(host, "POST", path, "nickname=" + "a" * 4097)[0] == 413 and seen == []
    c = http.client.HTTPConnection(host, timeout=5)
    c.putrequest("POST", path, skip_host=True); c.putheader("Host", host); c.endheaders()        # no Content-Length at all
    assert c.getresponse().status == 413


def test_values_are_html_escaped_in_the_page(srv):
    _server, cfg, _seen, host, path = srv
    cfg.nickname = '"><script>alert(1)</script>'
    page = call(host, "GET", path)[1]
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_rename_sends_the_token_and_new_name_and_survives_failures():
    from alongside_agent.settings import rename_on_server
    import httpx
    seen = []
    def handler(req):
        seen.append((req.method, req.url.path, req.headers["authorization"], json.loads(req.content)))
        return httpx.Response(200, json={})
    cfg = Config(server_url="https://a.example/", nickname="bea", tokens={"https://a.example": "tok"})
    assert rename_on_server(cfg, httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == [("PATCH", "/api/me", "Bearer tok", {"nickname": "bea"})]
    assert not rename_on_server(Config(server_url="https://a.example", nickname="bea"), httpx.Client(transport=httpx.MockTransport(handler)))   # no session: nothing sent
    assert len(seen) == 1
    assert not rename_on_server(cfg, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))                              # server error: no crash
