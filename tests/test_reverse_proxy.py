"""Family Quest behind an HTTPS reverse proxy under a sub-path (e.g. https://ha.example.org/familyquest/ through the
NGINX app of Home Assistant): the client address behind trusted proxies (loginlog.client_ip), Home Assistant user
headers only through ingress, the public address for links and QR codes, the sub-path itself (a prefix-stripping
proxy in front of the app, as NGINX with «proxy_pass …:8099/» does) and the NGINX help (netinfo.nginx_snippet)."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from familyquest import backup, loginlog, netinfo
from familyquest.db import DEFAULT_SETTINGS
from test_api import setup_family

NGINX = ("172.30.33.4", 40000)               # the NGINX app in the Home Assistant network
SUGGESTED = "172.30.32.0/23"                 # the whole Home Assistant network – only as an own entry of the parents
ENTRY = netinfo.NGINX_PROXY                  # the entry «NGINX app»: only the NGINX app's own address
REAL_HOME_ACCESS = netinfo.home_access


@pytest.fixture(autouse=True)
def _fresh_block_log(monkeypatch):
    """netfilter logs a refused address at most once a minute – the refusals here must not hide those of other tests."""
    from familyquest import netfilter
    monkeypatch.setattr(netfilter, "_last_logged", {})


@pytest.fixture(autouse=True)
def _nginx_cache(monkeypatch):
    """The cached address of the NGINX app starts empty in every test, and no real DNS lookup of core-nginx-proxy."""
    monkeypatch.setattr(netinfo, "_NGINX_IPS", {"ips": [], "at": None, "busy": False, "loop": None})
    dns: dict = {}

    async def fake_dns(host):
        dns.setdefault("asked", []).append(host)
        return list(dns.get("answer", []))
    monkeypatch.setattr(netinfo, "_DNS", fake_dns)
    return dns


def _nginx_at(*ips):
    """The NGINX app's address(es) as if just looked up."""
    netinfo._NGINX_IPS.update(ips=list(ips), at=netinfo._now())


def _via(client, peer):
    return TestClient(client.app, client=peer)


# ---------------------------------------------------------------- client_ip
def test_forwarded_for_ignored_from_untrusted_client(client):
    ph, _, _ = setup_family(client)
    ip = client.get("/api/parent/my-address", headers={**ph, "X-Forwarded-For": "10.9.9.9", "X-Real-IP": "10.8.8.8"}).json()["ip"]
    assert ip == "testclient"
    # the NGINX app before it is trusted: its own address
    nginx = _via(client, NGINX)
    assert nginx.get("/api/parent/my-address", headers={**ph, "X-Forwarded-For": "192.168.1.23"}).json()["ip"] == "172.30.33.4"


def test_forwarded_for_from_trusted_proxy(client):
    ph, _, _ = setup_family(client)
    client.app.state.fq.db.set_setting("trusted_proxies", [ENTRY])
    _nginx_at("172.30.33.4")
    nginx = _via(client, NGINX)
    me = lambda **hd: nginx.get("/api/parent/my-address", headers={**ph, **hd}).json()["ip"]   # noqa: E731
    # right-most address that is not a trusted proxy: the left part could come from the client itself
    assert me(**{"X-Forwarded-For": "6.6.6.6, 192.168.1.23"}) == "192.168.1.23"
    # another app of Home Assistant is not trusted behind NGINX: it is the client (finding: not skipped any more)
    assert me(**{"X-Forwarded-For": "192.168.1.23, 172.30.33.9"}) == "172.30.33.9"
    assert me(**{"X-Real-IP": "192.168.1.24"}) == "192.168.1.24"             # fallback without X-Forwarded-For
    assert me(**{"X-Forwarded-For": "192.168.1.25", "X-Real-IP": "6.6.6.6"}) == "192.168.1.25"
    assert me(**{"X-Forwarded-For": "6.6.6.6, not-an-ip"}) == "172.30.33.4"   # garbage: never further left
    assert me() == "172.30.33.4"
    # a client outside the trusted proxies still cannot claim an address
    assert client.get("/api/parent/my-address", headers={**ph, "X-Forwarded-For": "192.168.1.23"}).json()["ip"] == "testclient"


def test_ingress_unchanged():
    req = SimpleNamespace(client=SimpleNamespace(host="172.30.32.2"), headers={"x-forwarded-for": "192.168.1.23, 172.30.32.1"})
    assert loginlog.client_ip(req) == "192.168.1.23"
    req = SimpleNamespace(client=SimpleNamespace(host="192.168.1.50"), headers={"x-forwarded-for": "1.2.3.4"})
    assert loginlog.client_ip(req) == "192.168.1.50"
    # NGINX between the browser and ingress? Its address is skipped when trusted
    assert loginlog.forwarded_ip("172.30.32.2", {"x-forwarded-for": "192.168.1.7, 172.30.33.4"}, []) == "192.168.1.7"
    assert loginlog.forwarded_ip("172.30.32.2", {"x-forwarded-for": "192.168.1.7, 10.0.0.2"}, ["10.0.0.2"]) == "192.168.1.7"


def test_network_filter_blocks_spoofed_forwarded_for(client):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["192.168.1.0/24"])
    # an outside client claiming a home address is still refused
    for c in (client, _via(client, ("6.6.6.6", 1))):
        assert c.get("/api/info", headers={"X-Forwarded-For": "192.168.1.23"}).status_code == 403
    fq.db.set_setting("trusted_proxies", [ENTRY])
    _nginx_at("172.30.33.4")
    nginx = _via(client, NGINX)
    assert nginx.get("/api/info", headers={"X-Forwarded-For": "192.168.1.23"}).status_code == 200
    assert nginx.get("/api/info", headers={"X-Forwarded-For": "192.168.1.23, 6.6.6.6"}).status_code == 403   # NGINX saw 6.6.6.6


def test_ha_user_headers_only_through_ingress(client):
    from familyquest.api.auth import ha_user, via_ingress
    client.app.state.fq.db.set_setting("trusted_proxies", [ENTRY])
    _nginx_at("172.30.33.4")
    HA = {"X-Remote-User-Id": "abc", "X-Remote-User-Name": "papa"}
    nginx = _via(client, NGINX)
    assert nginx.post("/api/parent/ha-login", headers=HA).json()["ha_user"] is None
    assert nginx.get("/api/info", headers=HA).json()["via_ha"] is False
    assert _via(client, ("172.30.32.2", 1)).get("/api/info", headers=HA).json()["via_ha"] is True
    req = SimpleNamespace(client=SimpleNamespace(host="172.30.33.4"), headers={"x-remote-user-id": "abc"})
    assert not via_ingress(req) and ha_user(req) is None


# ---------------------------------------------------------------- public address
def test_public_url_save_get_and_reset(client):
    ph, _, _ = setup_family(client)
    d = client.get("/api/parent/direct-access", headers=ph).json()
    assert d["public_url"] == "" and d["trusted_proxies"] == [] and d["detected"] is None and "hostname" in d
    r = client.put("/api/parent/public-access", json={"public_url": " HTTPS://Ha.Example.org/familyquest", "trusted_proxies": [SUGGESTED]}, headers=ph)
    assert r.status_code == 200, r.text
    assert r.json()["public_url"] == "https://ha.example.org/familyquest/" and r.json()["trusted_proxies"] == [SUGGESTED]
    assert r.json()["base"] == "https://ha.example.org/familyquest/"
    assert client.get("/api/parent/direct-access", headers=ph).json()["public_url"] == "https://ha.example.org/familyquest/"
    # links of the app: the guest invitation and «Family Quest App» in Home Assistant
    assert netinfo.app_base(client.app.state.fq, {"ips": ["192.168.1.2"], "port": 8099}) == "https://ha.example.org/familyquest/"
    ingress = _via(client, ("172.30.32.2", 1))
    assert ingress.get("/api/app-link").json()["public_url"] == "https://ha.example.org/familyquest/"
    assert client.get("/api/app-link").json()["public_url"] is None                  # only for the parent area in HA
    # back to automatic
    r = client.put("/api/parent/public-access", json={"public_url": ""}, headers=ph).json()
    assert r["public_url"] == "" and r["trusted_proxies"] == [SUGGESTED]
    assert netinfo.app_base(client.app.state.fq, {"ips": ["192.168.1.2"], "port": 8099}) == "http://192.168.1.2:8099/"
    assert client.put("/api/parent/public-access", json={"trusted_proxies": []}, headers=ph).json()["trusted_proxies"] == []


@pytest.mark.parametrize("bad", ["ftp://ha.example.org/", "https://user:pw@ha.example.org/", "https://ha.example.org/?x=1",
                                 "https://ha.example.org/#x", "javascript:alert(1)", "https://", "ha.example.org/familyquest",
                                 "https://ha.example.org/a b/", "https://ha.example.org/x;y/", "https://ha.example.org/../x/",
                                 "https://ha.example.org:99999/", "https://ha_example.org/", "https://ha.example.org/{x}/", 5, ["x"]])
def test_public_url_validation(client, bad):
    ph, _, _ = setup_family(client)
    assert client.put("/api/parent/public-access", json={"public_url": bad}, headers=ph).status_code == 400
    assert client.put("/api/parent/settings", json={"public_url": bad}, headers=ph).status_code == 400   # also the general one


def test_public_url_normalised():
    c = netinfo.clean_public_url
    assert c("https://ha.example.org") == "https://ha.example.org/"
    assert c("https://ha.example.org/familyquest") == "https://ha.example.org/familyquest/"
    assert c("http://192.168.1.10:8099/") == "http://192.168.1.10:8099/"
    assert c("http://[fd00::1]:8099") == "http://[fd00::1]:8099/"
    assert c("  ") == ""


def test_trusted_proxies_validation_and_lock_out(client):
    ph, _, _ = setup_family(client)
    put = lambda v, c=client: c.put("/api/parent/public-access", json={"trusted_proxies": v}, headers=ph)   # noqa: E731
    assert put(["nonsense"]).status_code == 400
    assert put(["0.0.0.0/0"]).status_code == 400 and put(["::/0"]).status_code == 400
    assert put("172.30.32.0/23, 10.0.0.1").json()["trusted_proxies"] == [SUGGESTED, "10.0.0.1/32"]   # own entries still work
    assert put("10.0.0.1, Core-Nginx-Proxy").json()["trusted_proxies"] == ["10.0.0.1/32", ENTRY]       # the entry «NGINX app»
    assert put(["core-nginx-proxyx"]).status_code == 400 and put(["nginx"]).status_code == 400
    # through NGINX: trusting it would make this parent 6.6.6.6 – outside the parent networks → refused
    fq = client.app.state.fq
    fq.db.set_setting("trusted_proxies", [])
    fq.db.set_setting("parent_networks", ["172.30.32.0/23", "192.168.1.0/24"])
    nginx = TestClient(client.app, client=NGINX, headers={"X-Forwarded-For": "6.6.6.6"})
    assert put([SUGGESTED], nginx).status_code == 400
    nginx.headers["X-Forwarded-For"] = "192.168.1.5"
    assert put([SUGGESTED], nginx).status_code == 200


def test_detected_address_only_from_trusted_proxy(client):
    ph, _, _ = setup_family(client)
    hd = {**ph, "X-Forwarded-Proto": "https", "X-Forwarded-Host": "ha.example.org", "X-Forwarded-Prefix": "/familyquest"}
    nginx = _via(client, NGINX)
    assert nginx.get("/api/parent/direct-access", headers=hd).json()["detected"] is None
    client.app.state.fq.db.set_setting("trusted_proxies", [ENTRY])
    _nginx_at("172.30.33.4")
    d = nginx.get("/api/parent/direct-access", headers=hd).json()
    assert d["detected"] == "https://ha.example.org/familyquest/" and d["via_proxy"] and d["public_url"] == ""   # only a suggestion
    assert client.get("/api/parent/direct-access", headers=hd).json()["detected"] is None
    hd["X-Forwarded-Prefix"] = "/x;evil{"
    assert nginx.get("/api/parent/direct-access", headers=hd).json()["detected"] is None


def test_guest_invitation_carries_the_base(client):
    ph, mia, _ = setup_family(client)
    from familyquest.api.community import _with_wifi
    fq = client.app.state.fq
    fq.db.set_setting("public_url", "https://ha.example.org/familyquest/")
    out = _with_wifi(fq, {"invite": {}, "access": {"ips": ["192.168.1.2"], "port": 8099, "hostname": "x", "networks": [],
                                                   "ipv6_networks": ["2a02:1210:1:2::/64"]}})
    assert out["access"]["base"] == "https://ha.example.org/familyquest/"
    assert not {"hostname", "networks", "ipv6_networks"} & set(out["access"])


# ---------------------------------------------------------------- sub-path
def _prefixed(app, prefix="/familyquest"):
    """What NGINX does with «location /familyquest/ { proxy_pass http://…:8099/; }»: the prefix is cut off."""
    async def asgi(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope["path"]
            if not path.startswith(prefix + "/"):
                await send({"type": "http.response.start", "status": 404, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
            scope = {**scope, "path": path[len(prefix):], "raw_path": path[len(prefix):].encode()}
        await app(scope, receive, send)
    return asgi


def test_sub_path(client):
    import re
    c = TestClient(_prefixed(client.app), follow_redirects=False)
    r = c.get("/familyquest/")
    assert r.status_code == 200 and "<html" in r.text.lower()
    refs = re.findall(r"""(?:src|href)=["']([^"']+)""", r.text)
    assert refs and not [x for x in refs if x.startswith("/")], refs          # only relative assets
    assert c.get("/familyquest/api/info").json()["setup_needed"] is True
    for f in ("kid.js", "manifest.webmanifest", "sw.js", "img/icon.svg", "i18n/de-CH.json"):
        assert c.get("/familyquest/" + f).status_code == 200, f
    r = c.get("/familyquest/app/")
    assert r.status_code == 307 and r.headers["location"] == "../app"           # relative: stays under the prefix
    r = c.get("/familyquest/eltern")
    assert r.status_code == 307 and not r.headers["location"].startswith("/")
    man = c.get("/familyquest/manifest.webmanifest").json()
    assert not str(man.get("start_url", "./")).startswith("/") and not str(man.get("scope", "./")).startswith("/")
    for page in ("app", "parents", "guest", "planner"):
        r = c.get("/familyquest/" + page)
        assert r.status_code == 200, page
        assert not [x for x in re.findall(r"""(?:src|href)=["']([^"']+)""", r.text) if x.startswith("/")], page


# ---------------------------------------------------------------- NGINX help
def _fake_access(monkeypatch, **kw):
    acc = {"enabled": True, "port": 8099, "default_port": 8099, "ips": ["192.168.1.10"], "networks": ["192.168.1.0/24"],
           "hostname": "a0d7b954-family-quest", **kw}

    async def fake(s):
        return dict(acc)
    monkeypatch.setattr(netinfo, "home_access", fake)


def test_nginx_snippet_content(client, monkeypatch):
    ph, _, _ = setup_family(client)
    _fake_access(monkeypatch)
    client.put("/api/parent/public-access", json={"public_url": "https://ha.example.org/fq/"}, headers=ph)
    d = client.get("/api/parent/nginx-snippet", headers=ph).json()
    t = d["text"]
    assert "location /fq/ {" in t and "location = /fq {" in t and "return 301 /fq/;" in t
    assert "proxy_pass http://a0d7b954-family-quest:8099/;" in t
    assert "allow 192.168.0.0/16;" in t and "deny all;" in t
    assert "X-Forwarded-Prefix /fq;" in t and "$proxy_add_x_forwarded_for" in t and "$http_upgrade" in t
    assert d["file"] == "nginx_proxy_default_familyquest.conf" and not d["exists"]
    # the allowed networks of the app win over the guessed home network
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["10.1.0.0/16", "10.2.0.0-10.2.0.255"])   # (the test client itself is outside now)
    t = netinfo.nginx_snippet(fq, {"hostname": "h", "networks": ["192.168.1.0/24"]})["text"]
    fq.db.set_setting("allowed_networks", [])
    assert "allow 10.1.0.0/16;" in t and "allow 10.2.0.0/24;" in t and "192.168.1.0/24" not in t
    # no public address yet: /familyquest/
    client.put("/api/parent/public-access", json={"public_url": ""}, headers=ph)
    assert "location /familyquest/ {" in client.get("/api/parent/nginx-snippet", headers=ph).json()["text"]


def test_nginx_snippet_without_allowed_networks_lets_the_whole_home_network_in(client, monkeypatch):
    """No allowed networks: every private range and the IPv6 ULA – not only Home Assistant's own subnet (a phone in
    another VLAN, e.g. 192.168.10.82 while Home Assistant is in 192.168.35.x, got «403 Forbidden»). Never the internet."""
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", [])
    d = netinfo.nginx_snippet(fq, {"hostname": "h", "networks": ["192.168.35.0/24"]})
    assert d["networks"] == ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12", "fc00::/7"] and d["source"] == "private"
    t = d["text"]
    for n in d["networks"]:
        assert f"    allow {n};\n" in t
    assert "192.168.35.0/24" not in t and "0.0.0.0/0" not in t and "::/0" not in t and "allow all" not in t
    assert t.index("allow fc00::/7;") < t.index("deny all;")
    # the Home Assistant network is denied before every allow line (172.16.0.0/12 covers it)
    assert t.index("deny 172.30.32.0/23;") < t.index("allow ") and "deny fd0c:ac1e:2100::/48;" in t


def test_nginx_snippet_allowed_networks_exactly_ipv4_and_ipv6(client, monkeypatch):
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["192.168.8.0/21", "2a02:1210:abcd::/48", "fd29:1::-fd29:1::ff", "10.9.9.9"])
    try:
        d = netinfo.nginx_snippet(fq, {"hostname": "h", "networks": ["192.168.35.0/24"]})
    finally:
        fq.db.set_setting("allowed_networks", [])
    assert d["source"] == "allowed"
    assert d["networks"] == ["192.168.8.0/21", "2a02:1210:abcd::/48", "fd29:1::/120", "10.9.9.9/32"]
    allows = [ln.strip() for ln in d["text"].splitlines() if ln.strip().startswith("allow ")]
    assert allows == [f"allow {n};" for n in d["networks"]]
    # the whole internet is never let in – only it: the private networks instead
    fq.db.set_setting("allowed_networks", ["0.0.0.0/0", "::/0"])
    try:
        d = netinfo.nginx_snippet(fq, {"hostname": "h"})
    finally:
        fq.db.set_setting("allowed_networks", [])
    assert d["source"] == "private" and "0.0.0.0/0" not in d["text"] and "::/0" not in d["text"]


def test_nginx_snippet_hostname_is_checked(client, monkeypatch):
    ph, _, _ = setup_family(client)
    _fake_access(monkeypatch, hostname=None)
    assert "proxy_pass http://192.168.1.10:8099/;" in client.get("/api/parent/nginx-snippet", headers=ph).json()["text"]


def test_nginx_snippet_write(client, monkeypatch, tmp_path):
    ph, _, _ = setup_family(client)
    _fake_access(monkeypatch)
    share = tmp_path / "share_x"
    client.app.state.fq.settings.share_dir = share
    monkeypatch.delenv("FQ_SHARE_DIR", raising=False)
    assert client.post("/api/parent/nginx-snippet", json={}, headers=ph).status_code == 400       # no /share
    share.mkdir()
    r = client.post("/api/parent/nginx-snippet", json={"overwrite": False}, headers=ph)
    assert r.status_code == 200 and r.json()["written"]
    f = share / "nginx_proxy_default_familyquest.conf"
    assert "proxy_pass http://a0d7b954-family-quest:8099/;" in f.read_text()
    assert client.post("/api/parent/nginx-snippet", json={}, headers=ph).json()["written"] is False   # the same: nothing to do
    f.write_text("# my own\n")
    assert client.post("/api/parent/nginx-snippet", json={"overwrite": False}, headers=ph).status_code == 409
    assert f.read_text() == "# my own\n"                                       # never silently overwritten
    assert client.get("/api/parent/nginx-snippet", headers=ph).json()["exists"] is True
    assert client.post("/api/parent/nginx-snippet", json={"overwrite": True}, headers=ph).json()["written"]
    assert "deny all;" in f.read_text()
    assert client.post("/api/parent/nginx-snippet", json={"path": "/etc/x"}, headers=ph).status_code == 422   # one fixed file
    assert client.post("/api/parent/nginx-snippet", json={}).status_code in (401, 403)                     # parents only


@pytest.mark.parametrize("slug,dev,file,path", [
    ("family_quest", "", "nginx_proxy_default_familyquest.conf", "/familyquest/"),
    ("family_quest_beta", "", "nginx_proxy_default_familyquest_beta.conf", "/familyquest-beta/"),
    ("family_quest_dev", "dev", "nginx_proxy_default_familyquest_dev.conf", "/familyquest-dev/"),
])
def test_nginx_file_and_path_per_channel(client, monkeypatch, slug, dev, file, path):
    """Stable, beta and dev side by side behind one NGINX app: each its own file and default path."""
    from familyquest import channel
    monkeypatch.setattr(channel, "_channel", dev)
    monkeypatch.setattr(client.app.state.fq.settings, "entity_prefix", slug)
    ph, _, _ = setup_family(client)
    _fake_access(monkeypatch)
    d = client.get("/api/parent/nginx-snippet", headers=ph).json()
    assert d["file"] == file and d["path"] == path and d["default_path"] == path
    assert d["file"].startswith("nginx_proxy_default") and d["file"].endswith(".conf")   # the NGINX app's include
    assert f"location {path} {{" in d["text"] and f"location = {path.rstrip('/')} {{" in d["text"]
    # an own public address still wins
    client.put("/api/parent/public-access", json={"public_url": "https://ha.example.org/x/"}, headers=ph)
    assert client.get("/api/parent/nginx-snippet", headers=ph).json()["path"] == "/x/"


def test_nginx_names_differ():
    from familyquest import channel
    seen = set()
    for slug, dev in (("family_quest", ""), ("family_quest_beta", ""), ("family_quest_dev", "dev"), ("family_quest", "dev")):
        channel._channel, old = dev, channel._channel
        try:
            seen.add(netinfo.nginx_names(SimpleNamespace(entity_prefix=slug)))
        finally:
            channel._channel = old
    assert len(seen) == 3          # the dev marker alone makes the dev channel too


def test_nginx_write_in_dev_keeps_the_stable_file(client, monkeypatch, tmp_path):
    from familyquest import channel
    ph, _, _ = setup_family(client)
    _fake_access(monkeypatch)
    share = tmp_path / "share_y"
    share.mkdir()
    stable = share / "nginx_proxy_default_familyquest.conf"
    stable.write_text("# the stable app's block\n")
    client.app.state.fq.settings.share_dir = share
    monkeypatch.delenv("FQ_SHARE_DIR", raising=False)
    monkeypatch.setattr(channel, "_channel", "dev")
    monkeypatch.setattr(client.app.state.fq.settings, "entity_prefix", "family_quest_dev")
    r = client.post("/api/parent/nginx-snippet", json={"overwrite": True}, headers=ph)
    assert r.status_code == 200 and r.json()["written"]
    assert stable.read_text() == "# the stable app's block\n"
    assert "location /familyquest-dev/ {" in (share / "nginx_proxy_default_familyquest_dev.conf").read_text()


def test_nabu_casa_warning():
    """Nabu Casa only reaches the Home Assistant login: a hint and a warning (with a confirm) in the link settings."""
    import json
    from pathlib import Path
    web = Path(netinfo.__file__).resolve().parent.parent / "web"
    js = (web / "parent-settings.js").read_text(encoding="utf-8")
    keys = ["This address only leads to the Home Assistant login – QR code and guest links will not work.",
            "Away from home with Nabu Casa: open Family Quest in Home Assistant (sidebar) – parents and children linked "
            "to a Home Assistant user. QR code, tablets without login and guests need the home network or your own "
            "domain (NGINX).", "Save anyway"]
    assert "function isNabuCasa" in js and "nabu\\.casa" in js and "confirmDialog" in js
    for k in keys:
        assert f'T("{k}")' in js, k
    for f in sorted(web.glob("i18n/*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        assert all(d.get(k) for k in keys), f.name


# ---------------------------------------------------------------- backup
def test_settings_are_environment_values():
    for k in ("public_url", "trusted_proxies"):
        assert k in DEFAULT_SETTINGS and backup.setting_kind(k, None) == backup.ENV


# ---------------------------------------------------------------- HTTPS setup through the Supervisor (NGINX app)
import copy  # noqa: E402
import json as _json  # noqa: E402

import httpx  # noqa: E402

NGINX_OPTIONS = {"domain": "ha.example.org", "certfile": "fullchain.pem", "keyfile": "privkey.pem", "hsts": "max-age=31536000",
                 "cloudflare": False, "real_ip_from": [],
                 "customize": {"active": False, "default": "nginx_proxy_default*.conf", "servers": "nginx_proxy/*.conf"}}


class FakeSupervisor:
    """The Supervisor API and the App URL, as an httpx.MockTransport: the NGINX app's info/options/restart/start, and
    <App URL>api/info answering as NGINX would (`site`: before / after the block is active)."""

    def __init__(self, installed=True, state="started", options=None, role="manager", site_before=None, site_after=None,
                 internal=None, ip="172.30.33.4"):
        self.installed, self.state, self.role, self.ip = installed, state, role, ip
        self.network = {"interfaces": []}
        self.options = copy.deepcopy(options or NGINX_OPTIONS)
        self.calls: list[tuple[str, str, object]] = []
        self.site_before = site_before or (404, "text/html", "<html>Home Assistant</html>")
        self.site_after = site_after or (403, "text/html", "<html>403 Forbidden</html>")
        self.internal = internal
        self.restarted = False

    def site(self):
        return self.site_after if self.restarted and self.options["customize"]["active"] else self.site_before

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = _json.loads(req.content) if req.content else None
        self.calls.append((req.method, req.url.host + req.url.path, body))
        if req.url.host == "supervisor":
            if req.url.path == "/addons/self/info":
                return httpx.Response(200, json={"result": "ok", "data": {}})
            if req.url.path == "/addons/core_nginx_proxy/info":
                if not self.installed:
                    return httpx.Response(400, json={"result": "error", "message": "Addon is not installed"})
                return httpx.Response(200, json={"result": "ok", "data": {
                    "version": "3.11.0", "state": self.state, "options": copy.deepcopy(self.options),
                    "ip_address": self.ip if self.state == "started" else "0.0.0.0"}})
            if req.url.path == "/network/info":
                return httpx.Response(200, json={"result": "ok", "data": copy.deepcopy(self.network)})
            if req.method == "POST" and self.role != "manager":
                return httpx.Response(403, json={"result": "error", "message": "Forbidden"})
            if req.url.path == "/addons/core_nginx_proxy/options":
                self.options = body["options"]
                return httpx.Response(200, json={"result": "ok", "data": {}})
            if req.url.path in ("/addons/core_nginx_proxy/restart", "/addons/core_nginx_proxy/start"):
                self.state, self.restarted = "started", True
                return httpx.Response(200, json={"result": "ok", "data": {}})
            return httpx.Response(404, json={"result": "error", "message": "?"})
        if req.url.host == "core-nginx-proxy":
            self.last_internal = req
            if self.internal is None:
                raise httpx.ConnectError("no route")
            st, ct, txt = self.internal
            return httpx.Response(st, headers={"content-type": ct}, text=txt)
        if req.url.host in ("ha.example.org", "ha.yota.ch"):
            st, ct, txt = self.site()
            if st is None:
                raise httpx.ConnectError("unreachable")
            return httpx.Response(st, headers={"content-type": ct}, text=txt)
        raise httpx.ConnectError("unknown host")


@pytest.fixture
def sup(client, monkeypatch, tmp_path):
    share = tmp_path / "share_n"
    share.mkdir()
    client.app.state.fq.settings.share_dir = share
    client.app.state.fq.settings.ha_token = "dummy"
    monkeypatch.delenv("FQ_SHARE_DIR", raising=False)
    monkeypatch.delenv("FQ_SUPERVISOR_URL", raising=False)
    _fake_access(monkeypatch)

    async def no_wait(_s):
        return None
    monkeypatch.setattr(netinfo, "_SLEEP", no_wait)
    fake = FakeSupervisor()
    monkeypatch.setattr(netinfo, "_TRANSPORT", httpx.MockTransport(fake))
    # the restart after setup / undo runs in the background: collected here, run by _bg (on the app's own loop)
    fake.pending = []
    monkeypatch.setattr(netinfo, "_SPAWN", fake.pending.append)
    monkeypatch.setattr(netinfo, "_JOBS", {})
    yield fake
    for coro in fake.pending:                       # never run by the test: closed (no «never awaited» warning)
        coro.close()
    client.app.state.fq.settings.ha_token = None


def _bg(client, sup):
    """Run the background restarts setup / undo scheduled (after their answer)."""
    async def run(coro):
        await coro
    while sup.pending:
        client.portal.call(run, sup.pending.pop(0))


def _https(client, ph, url="https://ha.example.org/familyquest/"):
    assert client.put("/api/parent/public-access", json={"public_url": url}, headers=ph).status_code == 200


def test_nginx_status_not_installed(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    sup.installed = False
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["installed"] is False and d["addon_link"] == "/hassio/addon/core_nginx_proxy/info" and d["error"] is None
    r = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert r["result"] == "not_installed" and r["addon_link"] == "/hassio/addon/core_nginx_proxy/info"
    assert not [c for c in sup.calls if c[0] == "POST"]


def test_nginx_status_inactive_and_active(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["installed"] and d["running"] and d["version"] == "3.11.0" and d["https"] and not d["nabu"]
    assert d["customize_active"] is False and d["default_matches"] and d["domain_matches"]
    assert d["file_exists"] is False and d["test"] == "not_active" and not d["ready"] and not d["undo"]
    # set up by hand: active, our file, NGINX answers 403 (the app is not in the home network)
    sup.options["customize"]["active"] = True
    sup.restarted = True
    assert client.post("/api/parent/nginx-snippet", json={}, headers=ph).json()["written"]
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["customize_active"] and d["file_exists"] and d["file_current"] and d["file_ours"]
    # NGINX passes the requests on – but without the trusted proxy Family Quest blocks everybody behind it: not ready
    assert d["test"] == "active" and d["reachable"] and not d["ready"] and d["proxy_trusted"] is False
    client.app.state.fq.db.set_setting("trusted_proxies", ["172.30.0.0/16"])          # a wider network covers it
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["proxy_trusted"] and d["ready"] and not d["needs_update"]
    assert d["allow"] == netinfo.PRIVATE_NETS and d["allow_source"] == "private"
    # the allowed networks change later: the file in /share is outdated – «Update HTTPS»
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["192.168.0.0/16", "fd00::/8"])   # (the test client itself is outside now)
    try:
        d = client.portal.call(netinfo.nginx_status, fq, False)
    finally:
        fq.db.set_setting("allowed_networks", [])
    assert d["needs_update"] is True and d["allow_source"] == "allowed" and d["allow"] == ["192.168.0.0/16", "fd00::/8"]
    assert client.get("/api/parent/nginx-status", headers=ph).json()["needs_update"] is False
    # the App URL changes later: «Update HTTPS»
    _https(client, ph, "https://ha.example.org/fq2/")
    assert client.get("/api/parent/nginx-status", headers=ph).json()["needs_update"] is True


def test_nginx_status_default_and_domain_mismatch(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph, "https://other.example.org/familyquest/")
    sup.options["customize"]["default"] = "my_own.conf"
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["default_matches"] is False and d["customize_default"] == "my_own.conf"
    assert d["domain_matches"] is False and d["domain"] == "ha.example.org"


def test_nginx_setup_needs_confirm(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    assert client.post("/api/parent/nginx-setup", json={}, headers=ph).status_code == 400
    assert client.post("/api/parent/nginx-setup", json={"confirm": False}, headers=ph).status_code == 400
    assert client.post("/api/parent/nginx-setup", json={"confirm": True, "domain": "x"}, headers=ph).status_code == 422
    assert not [c for c in sup.calls if c[0] == "POST"]
    assert not list(client.app.state.fq.settings.share_dir.iterdir())
    # only for an https App URL, never Nabu Casa
    _https(client, ph, "https://abc.ui.nabu.casa/familyquest/")
    assert client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).status_code == 400
    _https(client, ph, "http://192.168.1.10:8099/")
    assert client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).status_code == 400


def test_nginx_setup_full_options_restart_probe_and_undo(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    r = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    assert r.status_code == 200, r.text
    d = r.json()
    # the answer comes before the restart (the parent area may itself come through NGINX): restarting
    assert d["ok"] and d["result"] == "restarting" and d["restarting"] is True and "probe" not in d
    assert set(d["steps"]) == {"file", "proxy", "active", "default", "domain", "restart"}
    assert d["steps"]["file"]["changed"] and d["steps"]["active"]["changed"] and d["steps"]["restart"]["scheduled"]
    assert [c[1] for c in sup.calls if c[0] == "POST"] == ["supervisor/addons/core_nginx_proxy/options"]
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert st["restarting"] is True and st["test"] == "none" and not st["ready"]
    assert client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).status_code == 409   # one at a time
    _bg(client, sup)
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert st["restarting"] is False and st["restart_error"] is None and st["test"] == "active" and st["ready"]
    posts = [c for c in sup.calls if c[0] == "POST"]
    assert [p[1] for p in posts] == ["supervisor/addons/core_nginx_proxy/options", "supervisor/addons/core_nginx_proxy/restart"]
    want = copy.deepcopy(NGINX_OPTIONS)
    want["customize"]["active"] = True
    assert posts[0][2] == {"options": want}                  # the FULL options, only customize.active changed
    assert (client.app.state.fq.settings.share_dir / "nginx_proxy_default_familyquest.conf").is_file()
    # the probe ran after the restart
    order = [c[1] for c in sup.calls]
    assert max(i for i, c in enumerate(order) if c.startswith("ha.example.org")) > order.index("supervisor/addons/core_nginx_proxy/restart")
    assert client.get("/api/parent/nginx-status", headers=ph).json()["undo"] is True
    # again: nothing to change, the test finds it – no restart
    sup.calls.clear()
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["ok"] and d["result"] == "ok" and not d["restarting"] and d["probe"]["state"] == "active"
    assert not d["steps"]["restart"]["changed"] and not d["steps"]["proxy"]["changed"] and d["steps"]["test"]["ok"]
    assert not [c for c in sup.calls if c[0] == "POST"] and not sup.pending
    # undo: customize.active back to false, restart (after the answer as well)
    sup.calls.clear()
    u = client.post("/api/parent/nginx-undo", headers=ph)
    assert u.status_code == 200 and u.json()["result"] == "undone" and u.json()["restarting"] is True
    assert u.json()["via_nginx"] is False
    assert not [c for c in sup.calls if c[1].endswith("/restart")]
    _bg(client, sup)
    posts = [c for c in sup.calls if c[0] == "POST"]
    assert posts[0][2] == {"options": NGINX_OPTIONS} and posts[1][1] == "supervisor/addons/core_nginx_proxy/restart"
    assert sup.options == NGINX_OPTIONS and u.json()["file_removed"] is True
    assert not (client.app.state.fq.settings.share_dir / "nginx_proxy_default_familyquest.conf").exists()
    assert client.get("/api/parent/nginx-status", headers=ph).json()["undo"] is False
    assert client.post("/api/parent/nginx-undo", headers=ph).status_code == 400          # nothing to undo any more


def test_nginx_setup_restarts_when_nothing_changed_but_not_active(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    client.app.state.fq.db.set_setting("trusted_proxies", [SUGGESTED])
    sup.options["customize"]["active"] = True
    assert client.post("/api/parent/nginx-snippet", json={}, headers=ph).json()["written"]     # file there, never restarted
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["steps"]["restart"]["changed"] and d["ok"] and d["restarting"]
    _bg(client, sup)
    assert [c[1] for c in sup.calls if c[0] == "POST"] == ["supervisor/addons/core_nginx_proxy/restart"]
    assert client.get("/api/parent/nginx-status", headers=ph).json()["undo"] is False   # active was not changed by us


def test_nginx_setup_stopped_app_is_started(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    sup.state = "stopped"
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["ok"] and d["restarting"]
    _bg(client, sup)
    assert "supervisor/addons/core_nginx_proxy/start" in [c[1] for c in sup.calls]
    assert client.get("/api/parent/nginx-status", headers=ph).json()["running"]


def test_nginx_setup_default_mismatch_is_a_warning(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    sup.options["customize"]["default"] = "mine.conf"
    sup.site_after = sup.site_before                                     # our file is not included
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert not d["ok"] and d["steps"]["default"] == {"ok": False, "value": "mine.conf", "want": "nginx_proxy_default*.conf",
                                                    "changed": False}
    assert sup.options["customize"]["default"] == "mine.conf"           # never changed


def test_nginx_setup_existing_file_needs_overwrite(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    f = client.app.state.fq.settings.share_dir / "nginx_proxy_default_familyquest.conf"
    f.write_text("# mine\n")
    assert client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).status_code == 409
    assert f.read_text() == "# mine\n" and not [c for c in sup.calls if c[0] == "POST"]
    assert client.post("/api/parent/nginx-setup", json={"confirm": True, "overwrite": True}, headers=ph).json()["ok"]


def _allows(text: str, ip: str) -> bool:
    """Would NGINX let `ip` in: its allow / deny lines in order (the first match wins), read with ipaddress."""
    import ipaddress
    addr = ipaddress.ip_address(ip)
    for ln in text.splitlines():
        ln = ln.strip()
        if ln == "deny all;":
            return False
        for word, res in (("allow ", True), ("deny ", False)):
            if ln.startswith(word):
                net = ipaddress.ip_network(ln[len(word):].rstrip(";"), strict=False)
                if net.version == addr.version and addr in net:
                    return res
    return False


def _dev_fresh(client, sup, monkeypatch):
    """A fresh Dev install: Home Assistant at 192.168.35.35, no settings at all, the App URL of the user."""
    from familyquest import channel
    monkeypatch.setattr(channel, "_channel", "dev")
    monkeypatch.setattr(client.app.state.fq.settings, "entity_prefix", "family_quest_dev")
    _fake_access(monkeypatch, ips=["192.168.35.35"], networks=["192.168.35.0/24"], hostname="a0d7b954-family-quest-dev")
    sup.options["domain"] = "ha.yota.ch"
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    assert not fq.db.get_setting("allowed_networks") and not fq.db.get_setting("trusted_proxies")
    _https(client, ph, "https://ha.yota.ch/familyquest-dev/")
    return ph, client.app.state.fq.settings.share_dir / "nginx_proxy_default_familyquest_dev.conf"


def test_fresh_dev_install_lets_a_phone_in_another_vlan_in(client, sup, monkeypatch):
    """End to end: empty settings, «Set up now» – the phone at 192.168.10.82 (home Wi-Fi VLAN) may come in, while
    Home Assistant sits at 192.168.35.35. The internet stays outside."""
    ph, f = _dev_fresh(client, sup, monkeypatch)
    r = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert r["result"] == "restarting" and r["steps"]["file"]["changed"]
    _bg(client, sup)
    text = f.read_text()
    assert "location /familyquest-dev/ {" in text
    for ip in ("192.168.10.82", "192.168.35.35", "10.0.0.5", "172.20.1.2", "fd29:1234::82"):
        assert _allows(text, ip), ip
    # never the internet – nor the Home Assistant network (a tunnel app forwarding to NGINX comes from there)
    for ip in ("8.8.8.8", "2a00:1450::1", "100.64.0.1", "172.30.33.5", "172.30.32.1", "fd0c:ac1e:2100::5"):
        assert not _allows(text, ip), ip
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["file_current"] and not d["needs_update"] and d["allow_source"] == "private"


def test_old_narrow_dev_file_is_outdated_and_rewritten_without_a_question(client, sup, monkeypatch):
    """A block of an older version (only Home Assistant's own subnet): out of date, «Update HTTPS», and the setup
    rewrites it without the overwrite question – it is our own file (its header comment)."""
    ph, f = _dev_fresh(client, sup, monkeypatch)
    old = netinfo.nginx_snippet(client.app.state.fq, {"hostname": "a0d7b954-family-quest-dev"})["text"]
    old = old.replace("    allow 192.168.0.0/16;\n    allow 10.0.0.0/8;\n    allow 172.16.0.0/12;\n    allow fc00::/7;\n",
                      "    allow 192.168.35.0/24;\n")
    assert "allow 192.168.35.0/24;" in old and old.startswith(netinfo.NGINX_MARK)
    f.write_text(old)
    sup.options["customize"]["active"] = True
    assert not _allows(old, "192.168.10.82")
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["file_ours"] and not d["file_current"] and d["needs_update"] is True
    r = client.post("/api/parent/nginx-setup", json={"confirm": True, "overwrite": False}, headers=ph)
    assert r.status_code == 200 and r.json()["steps"]["file"]["changed"]
    _bg(client, sup)
    assert _allows(f.read_text(), "192.168.10.82") and "192.168.35.0/24" not in f.read_text()
    assert client.get("/api/parent/nginx-status", headers=ph).json()["needs_update"] is False
    # a file of someone else still needs the question
    f.write_text("# my own block\n")
    assert client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).status_code == 409
    assert f.read_text() == "# my own block\n"


def test_nginx_setup_without_manager_role(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    sup.role = "default"
    r = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    assert r.status_code == 403 and "manager role" in r.json()["detail"]
    # reading still works – the manual way stays
    assert client.get("/api/parent/nginx-status", headers=ph).json()["installed"] is True


def test_nginx_endpoints_parents_only(client, sup):
    ph, mia, _ = setup_family(client)
    _https(client, ph)
    kid = client.post("/api/login", json={"profile_id": mia, "pin": "1111"}).json()["token"]
    for hd in ({}, {"X-FQ-Token": kid}, {"X-FQ-Parent": kid}):
        assert client.get("/api/parent/nginx-status", headers=hd).status_code in (401, 403)
        assert client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=hd).status_code in (401, 403)
        assert client.post("/api/parent/nginx-undo", headers=hd).status_code in (401, 403)
    assert not [c for c in sup.calls if c[0] == "POST"]


@pytest.mark.parametrize("status,ctype,body,state", [
    (200, "application/json", '{"version": "dev", "setup_needed": false}', "ok"),
    (200, "application/json", '{"version": "0.1", "setup_needed": false}', "not_active"),      # another Family Quest
    (403, "text/html", "<html>403 Forbidden</html>", "active"),
    (403, "application/json", '{"detail": "Direct access is switched off – open Family Quest from Home Assistant"}', "refused_by_app"),
    (403, "application/json", '{"detail": "Not allowed from this network", "hint": "x"}', "refused_by_app"),
    (403, "application/json", '{"message": "x"}', "active"),
    (404, "text/html", "<html>404</html>", "not_active"),
    (200, "text/html", "<html>Home Assistant</html>", "not_active"),
    (200, "application/json", '{"message": "x"}', "not_active"),
    (301, "text/html", "", "not_active"),
    (None, "", "", "unreachable"),
])
def test_probe_classification(status, ctype, body, state):
    assert netinfo.classify_probe(status, body.encode(), ctype, "dev")["state"] == state


def test_probe_unreachable_and_internal_route(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    sup.site_before = (None, "", "")
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["test"] == "unreachable"
    # the NGINX app inside the Home Assistant network answers for the domain (Host and TLS name)
    sup.internal = (403, "text/html", "forbidden")
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["test"] == "active" and d["probe"]["via"] == "internal" and d["probe"]["public"] == "unreachable"
    inner = [c for c in sup.calls if c[1].startswith("core-nginx-proxy")][-1]
    assert inner[1] == "core-nginx-proxy/familyquest/api/info"
    assert sup.last_internal.headers["host"] == "ha.example.org" and sup.last_internal.extensions["sni_hostname"] == "ha.example.org"


REAL_OPTIONS = {"domain": "ha.yota.ch", "certfile": "fullchain.pem", "keyfile": "privkey.pem", "use_ssl_backend": False,
                "hsts": "max-age=31536000; includeSubDomains", "cloudflare": False,
                "customize": {"active": False, "servers": "nginx_proxy/*.conf"}}


def test_nginx_setup_real_options_default_absent(client, sup):
    """The options of a real NGINX app 4.5.3: customize.default absent, servers set, active false. Setup sets active and
    the standard default (our block is a location: the default include inside the HA server block), never servers;
    undo removes default again and switches active back off – both restart."""
    ph, _, _ = setup_family(client)
    sup.options = copy.deepcopy(REAL_OPTIONS)
    sup.calls.clear()
    _https(client, ph, "https://ha.yota.ch/familyquest-beta/")
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert st["default_missing"] is True and st["customize_active"] is False and st["domain_matches"] is True
    sup.site_after = (403, "text/html", "forbidden")
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["ok"], d
    assert d["steps"]["default"] == {"ok": True, "value": "nginx_proxy_default*.conf", "want": "nginx_proxy_default*.conf", "changed": True}
    _bg(client, sup)
    posts = [c for c in sup.calls if c[0] == "POST"]
    want = copy.deepcopy(REAL_OPTIONS)
    want["customize"] = {"active": True, "servers": "nginx_proxy/*.conf", "default": "nginx_proxy_default*.conf"}
    assert posts[0][2] == {"options": want} and posts[1][1].endswith("/restart")
    assert (client.app.state.fq.settings.share_dir / "nginx_proxy_default_familyquest.conf").is_file()
    sup.calls.clear()
    assert client.post("/api/parent/nginx-undo", headers=ph).json()["result"] == "undone"
    _bg(client, sup)
    posts = [c for c in sup.calls if c[0] == "POST"]
    assert posts[0][2] == {"options": REAL_OPTIONS} and posts[1][1].endswith("/restart")
    assert sup.options == REAL_OPTIONS


def test_nginx_setup_other_default_is_kept(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    sup.options["customize"]["default"] = "nginx_proxy_default_x.conf other*.conf"
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["steps"]["default"]["ok"] is False and d["steps"]["default"]["changed"] is False
    assert sup.options["customize"]["default"] == "nginx_proxy_default_x.conf other*.conf"
    # a matching pattern of its own is fine
    assert netinfo._default_matches("nginx_proxy_default*.conf", "nginx_proxy_default_familyquest_beta.conf")
    assert netinfo._default_matches("a.conf /share/nginx_proxy_default_fam*.conf", "nginx_proxy_default_familyquest.conf")
    assert not netinfo._default_matches("", "nginx_proxy_default_familyquest.conf")


# ---------------------------------------------------------------- the setup trusts the NGINX app (only its address)
def test_nginx_setup_adds_trusted_proxy_and_undo_removes_it(client, sup):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert st["proxy_trusted"] is False and st["proxy_entry"] == ENTRY and st["proxy_ips"] == ["172.30.33.4"]
    assert st["proxy_label"] == "NGINX app (172.30.33.4)" and st["proxy_nginx"] is False
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["steps"]["proxy"] == {"ok": True, "changed": True, "value": ENTRY, "label": "NGINX app (172.30.33.4)"}
    assert fq.db.get_setting("trusted_proxies") == [ENTRY] and fq.db.get_setting("nginx_undo")["proxy"] is True
    _bg(client, sup)
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert st["ready"] and st["proxy_nginx"]
    # undo takes it out again – only that entry
    fq.db.set_setting("trusted_proxies", ["10.0.0.2", ENTRY])
    r = client.post("/api/parent/nginx-undo", headers=ph).json()
    assert r["proxy_removed"] is True and fq.db.get_setting("trusted_proxies") == ["10.0.0.2"]
    _bg(client, sup)


def test_nginx_setup_keeps_existing_trusted_proxies(client, sup):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    fq.db.set_setting("trusted_proxies", ["10.0.0.2"])
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["steps"]["proxy"]["changed"] and fq.db.get_setting("trusted_proxies") == ["10.0.0.2/32", ENTRY]
    _bg(client, sup)
    # already covered by the parents' own entry: nothing added – and undo leaves the parents' entry alone
    client.post("/api/parent/nginx-undo", headers=ph)
    _bg(client, sup)
    fq.db.set_setting("trusted_proxies", [SUGGESTED, "10.0.0.2"])
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["steps"]["proxy"]["changed"] is False and "proxy" not in (fq.db.get_setting("nginx_undo") or {})
    _bg(client, sup)
    assert client.post("/api/parent/nginx-undo", headers=ph).json()["proxy_removed"] is False
    assert fq.db.get_setting("trusted_proxies") == [SUGGESTED, "10.0.0.2"]
    _bg(client, sup)


def test_nginx_setup_proxy_lock_out_changes_nothing(client, sup):
    """The trusted proxy goes through the checks of PUT /public-access: a parent coming through NGINX whose real
    address is not allowed would lock themselves out – refused before anything changes."""
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    fq.db.set_setting("allowed_networks", ["172.30.32.0/23"])           # only the NGINX app's own address is allowed
    nginx = _via(client, NGINX)
    r = nginx.post("/api/parent/nginx-setup", json={"confirm": True}, headers={**ph, "X-Forwarded-For": "192.168.1.23"})
    assert r.status_code == 400 and "lock you out" in r.json()["detail"]
    assert fq.db.get_setting("trusted_proxies") in (None, []) and not [c for c in sup.calls if c[0] == "POST"]
    assert not list(fq.settings.share_dir.iterdir()) and not sup.pending


def test_nginx_setup_answers_before_the_restart(client, sup):
    """The parent area may come through NGINX itself: the restart must not cut the setup request («Load failed»)."""
    ph, _, _ = setup_family(client)
    _https(client, ph)
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["restarting"] and len(sup.pending) == 1
    assert not [c for c in sup.calls if c[1].endswith(("/restart", "/start"))]
    _bg(client, sup)
    assert [c[1] for c in sup.calls if c[1].endswith(("/restart", "/start"))] == ["supervisor/addons/core_nginx_proxy/restart"]
    # a failing restart is reported by the status, not lost
    sup.calls.clear()
    sup.options["customize"]["active"] = False
    sup.role = "default"
    r = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    assert r.status_code == 403                                     # the options POST already fails – nothing scheduled
    sup.role = "manager"
    netinfo._schedule_restart(client.app.state.fq, "started", "test", "setup")
    sup.role = "default"
    _bg(client, sup)
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert st["restarting"] is False and "manager role" in st["restart_error"]


def test_nginx_undo_through_nginx_says_so(client, sup):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    _bg(client, sup)
    nginx = _via(client, NGINX)
    r = nginx.post("/api/parent/nginx-undo", headers={**ph, "X-Forwarded-For": "192.168.1.23"}).json()
    assert r["via_nginx"] is True and r["restarting"] is True
    assert fq.db.get_setting("trusted_proxies") == []
    _bg(client, sup)


# ---------------------------------------------------------------- the blocked page explains the untrusted proxy
def test_blocked_behind_untrusted_nginx_has_hint(client):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["192.168.0.0/16"])
    nginx = _via(client, ("172.30.33.16", 40000))
    xff = {"X-Forwarded-For": "192.168.10.82"}
    r = nginx.get("/", headers=xff)
    assert r.status_code == 403 and "172.30.33.16" in r.text
    assert "trusted proxies" in r.text and "+ NGINX app" in r.text and "172.30.32.0/23" not in r.text
    j = nginx.get("/api/info", headers=xff)
    assert j.status_code == 403 and "NGINX app" in j.json()["hint"]
    # with the trusted proxy: the phone's address counts – allowed
    fq.db.set_setting("trusted_proxies", [ENTRY])
    _nginx_at("172.30.33.16")
    assert nginx.get("/api/info", headers=xff).status_code == 200
    assert nginx.get("/api/parent/my-address", headers={**ph, **xff}).json()["ip"] == "192.168.10.82"


def test_blocked_without_proxy_signs_has_no_hint(client):
    setup_family(client)
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["192.168.0.0/16"])
    # from the Home Assistant network but without X-Forwarded-For
    r = _via(client, ("172.30.33.16", 40000)).get("/api/info")
    assert r.status_code == 403 and "hint" not in r.json()
    assert "trusted proxies" not in _via(client, ("172.30.33.16", 40000)).get("/").text
    # from outside 172.30.32.0/23 with X-Forwarded-For
    for peer in (("10.0.0.5", 1), ("6.6.6.6", 1)):
        r = _via(client, peer).get("/api/info", headers={"X-Forwarded-For": "192.168.10.82"})
        assert r.status_code == 403 and "hint" not in r.json()
        assert "trusted proxies" not in _via(client, peer).get("/", headers={"X-Forwarded-For": "192.168.10.82"}).text


# ---------------------------------------------------------------- review 1.2.2: only the NGINX app is trusted
def test_setup_trusts_only_the_nginx_app_not_home_assistant_core(client, sup):
    """The setup stores the entry «NGINX app», not 172.30.32.0/23: Home Assistant Core / host-network apps
    (172.30.32.1) and every other app container cannot claim an address in X-Forwarded-For."""
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    _bg(client, sup)
    assert fq.db.get_setting("trusted_proxies") == [ENTRY]
    fq.db.set_setting("allowed_networks", ["192.168.1.0/24"])
    xff = {"X-Forwarded-For": "192.168.1.23"}
    assert _via(client, NGINX).get("/api/info", headers=xff).status_code == 200
    for peer in ("172.30.32.1", "172.30.33.9", "172.30.32.200"):           # HA Core, another app – not trusted
        assert _via(client, (peer, 1)).get("/api/info", headers=xff).status_code == 403, peer
    assert _via(client, ("172.30.32.1", 1)).get("/api/parent/my-address", headers={**ph, **xff}).status_code == 403


def test_nginx_address_resolved_at_runtime_and_cached(client, sup, monkeypatch, _nginx_cache):
    """Supervisor first (its ip_address), DNS of core-nginx-proxy when that has none; kept 60 s, then asked again – a
    new address after a restart replaces the old one. Never Home Assistant Core or the Supervisor."""
    fq = client.app.state.fq
    run = lambda co: client.portal.call(lambda: co)      # noqa: E731
    clock = [1000.0]
    monkeypatch.setattr(netinfo, "_MONO", lambda: clock[0])
    assert run(netinfo.refresh_nginx_ips(fq.settings)) == ["172.30.33.4"]
    sup.ip = "172.30.33.7"                                                    # the NGINX app was restarted
    clock[0] += 30
    assert run(netinfo.refresh_nginx_ips(fq.settings)) == ["172.30.33.4"]  # cached
    clock[0] += 31
    assert run(netinfo.refresh_nginx_ips(fq.settings)) == ["172.30.33.7"]  # re-resolved
    assert netinfo.expand_proxies(fq.settings, [ENTRY, "10.0.0.2/32"]) == ["172.30.33.7/32", "10.0.0.2/32"]
    # the Supervisor names no usable address: DNS
    sup.ip = "172.30.32.1"
    _nginx_cache["answer"] = ["172.30.32.2", "172.30.33.8"]
    assert run(netinfo.refresh_nginx_ips(fq.settings, force=True)) == ["172.30.33.8"]
    assert _nginx_cache["asked"] == ["core-nginx-proxy"]
    # nothing found at all: the last address stays (rather than blocking everybody behind NGINX)
    _nginx_cache["answer"] = []
    assert run(netinfo.refresh_nginx_ips(fq.settings, force=True)) == ["172.30.33.8"]
    for bad in ("172.30.32.1", "172.30.32.2", "0.0.0.0", "8.8.8.8", "192.168.1.5", "x", None):
        assert netinfo._usable_nginx_ip(bad) is None, bad


def test_stale_address_is_refreshed_in_the_background(client, sup, monkeypatch):
    """Requests never wait for the lookup: a stale cache is refreshed in the background, the next request sees it."""
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    fq.db.set_setting("trusted_proxies", [ENTRY])
    fq.db.set_setting("allowed_networks", ["192.168.1.0/24"])
    clock = [5000.0]
    monkeypatch.setattr(netinfo, "_MONO", lambda: clock[0])
    _nginx_at("172.30.33.9")                                  # an old address
    sup.ip = "172.30.33.4"
    clock[0] += 61
    xff = {"X-Forwarded-For": "192.168.1.23"}
    nginx = _via(client, NGINX)
    nginx.get("/api/info", headers=xff)                       # stale: refreshed in the background

    async def settle():
        import asyncio
        for _ in range(50):
            if not netinfo._NGINX_IPS["busy"]:
                return
            await asyncio.sleep(0.01)
    client.portal.call(settle)
    assert netinfo.nginx_proxy_ips() == ["172.30.33.4"]
    assert nginx.get("/api/info", headers=xff).status_code == 200
    assert _via(client, ("172.30.33.9", 1)).get("/api/info", headers=xff).status_code == 403


def test_old_whole_network_entry_of_the_setup_is_migrated(client, sup):
    """1.2.2 betas: the setup added 172.30.32.0/23 (recorded in nginx_undo) – the next status replaces it by the entry
    «NGINX app». An entry the parents typed themselves stays."""
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    fq.db.set_setting("trusted_proxies", ["10.0.0.2/32", SUGGESTED])
    fq.db.set_setting("nginx_undo", {"proxy": True, "active": False})
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert fq.db.get_setting("trusted_proxies") == ["10.0.0.2/32", ENTRY]
    assert st["proxy_nginx"] and st["proxy_label"] == "NGINX app (172.30.33.4)" and st["proxy_trusted"]
    d = client.get("/api/parent/direct-access", headers=ph).json()
    assert d["trusted_proxies"] == ["10.0.0.2/32", ENTRY] and d["nginx_proxy"]["label"] == "NGINX app (172.30.33.4)"
    # the parents' own 172.30.32.0/23 (no record of the setup): untouched, still trusted
    fq.db.set_setting("nginx_undo", None)
    fq.db.set_setting("trusted_proxies", [SUGGESTED])
    st = client.get("/api/parent/nginx-status", headers=ph).json()
    assert fq.db.get_setting("trusted_proxies") == [SUGGESTED] and st["proxy_trusted"] and not st["proxy_nginx"]
    # the setup migrates as well – and adds nothing
    fq.db.set_setting("trusted_proxies", [SUGGESTED])
    fq.db.set_setting("nginx_undo", {"proxy": True})
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert d["steps"]["proxy"]["changed"] is False and fq.db.get_setting("trusted_proxies") == [ENTRY]
    _bg(client, sup)


def test_forwarded_ip_skips_home_assistant_addresses_only_through_ingress():
    """Behind the NGINX app an address of the Home Assistant network in X-Forwarded-For is an app that is not trusted:
    the client – never the address further left it may have made up."""
    xff = {"x-forwarded-for": "192.168.1.10, 172.30.33.5"}
    assert loginlog.forwarded_ip("172.30.33.4", xff, ["172.30.33.4/32"]) == "172.30.33.5"
    assert loginlog.forwarded_ip("172.30.33.4", xff, ["172.30.33.4/32", "172.30.33.5"]) == "192.168.1.10"   # trusted too
    assert loginlog.forwarded_ip("172.30.32.2", xff, []) == "192.168.1.10"          # ingress: Home Assistant's own proxies


def test_trusted_entry_through_the_app(client, sup):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _nginx_at("172.30.33.4")
    fq.db.set_setting("trusted_proxies", [ENTRY])
    nginx = _via(client, NGINX)
    assert nginx.get("/api/parent/my-address", headers={**ph, "X-Forwarded-For": "192.168.1.10, 172.30.33.5"}).json()["ip"] == "172.30.33.5"


# ---------------------------------------------------------------- review 1.2.2: the Home Assistant network is denied
def test_hassio_network_denied_before_own_allowed_networks(client):
    fq = client.app.state.fq
    fq.db.set_setting("allowed_networks", ["172.16.0.0/12", "192.168.1.0/24"])
    try:
        t = netinfo.nginx_snippet(fq, {"hostname": "h"})["text"]
    finally:
        fq.db.set_setting("allowed_networks", [])
    lines = [ln.strip() for ln in t.splitlines() if ln.strip().startswith(("allow ", "deny "))]
    assert lines[:2] == ["deny 172.30.32.0/23;", "deny fd0c:ac1e:2100::/48;"] and lines[-1] == "deny all;"
    assert not _allows(t, "172.30.33.5") and _allows(t, "172.20.1.1") and _allows(t, "192.168.1.5")


# ---------------------------------------------------------------- review 1.2.2: guests and IPv6 in the allow list
def test_guest_networks_are_let_in_by_nginx(client):
    fq = client.app.state.fq
    try:
        fq.db.set_setting("allowed_networks", ["192.168.1.0/24"])
        fq.db.set_setting("guest_networks", ["192.168.50.0/24"])
        d = netinfo.nginx_snippet(fq, {"hostname": "h"})
        assert d["networks"] == ["192.168.1.0/24", "192.168.50.0/24"] and d["source"] == "allowed"
        assert _allows(d["text"], "192.168.50.7") and not _allows(d["text"], "192.168.2.7")
        # no allowed networks: the private ranges already cover a private guest network – a global one comes too
        fq.db.set_setting("allowed_networks", [])
        fq.db.set_setting("guest_networks", ["192.168.50.0/24", "2a02:1210:9::/64"])
        d = netinfo.nginx_snippet(fq, {"hostname": "h"})
        assert d["networks"] == netinfo.PRIVATE_NETS + ["2a02:1210:9::/64"] and d["source"] == "private"
    finally:
        fq.db.set_setting("allowed_networks", [])
        fq.db.set_setting("guest_networks", [])


def test_ipv6_prefixes_of_home_assistant_are_allowed(client, sup):
    """A phone with a global IPv6 address (2a02:…) got 403: the IPv6 prefixes of Home Assistant's networks are let in
    (never link-local, ULA is in fc00::/7 already); own allowed networks stay exact."""
    fq = client.app.state.fq
    sup.network = {"interfaces": [
        {"primary": True, "ipv4": {"address": ["192.168.35.35/24"]},
         "ipv6": {"address": ["fe80::1c2:3ff:fe4:5/64", "2a02:1210:abcd:100:1c2:3ff:fe4:5/64", "fd29:1::5/64"]}},
        {"primary": False, "ipv4": {"address": []}, "ipv6": {"address": ["2a02:1210:abcd:200::17/128", "bad", "::1/128"]}}]}
    acc = client.portal.call(REAL_HOME_ACCESS, fq.settings)
    assert acc["networks"] == ["192.168.35.0/24"] and acc["ips"] == ["192.168.35.35"]
    assert acc["ipv6_networks"] == ["2a02:1210:abcd:100::/64", "2a02:1210:abcd:200::/64"]
    d = netinfo.nginx_snippet(fq, acc)
    assert d["networks"] == netinfo.PRIVATE_NETS + acc["ipv6_networks"]
    assert _allows(d["text"], "2a02:1210:abcd:100:aaaa::9") and not _allows(d["text"], "fe80::9")
    assert not _allows(d["text"], "2a00:1450::1")
    fq.db.set_setting("allowed_networks", ["192.168.35.0/24"])
    try:
        assert netinfo.nginx_snippet(fq, acc)["networks"] == ["192.168.35.0/24"]
    finally:
        fq.db.set_setting("allowed_networks", [])


# ---------------------------------------------------------------- review 1.2.2: the Supervisor allow-list
def test_supervisor_calls_only_allowed_paths(client, sup):
    """hassio_role: manager, limited in code: status, setup and undo only use SUPERVISOR_PATHS – never another app."""
    ph, _, _ = setup_family(client)
    _https(client, ph)
    client.get("/api/parent/nginx-status", headers=ph)
    client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    _bg(client, sup)
    client.get("/api/parent/nginx-status", headers=ph)
    client.post("/api/parent/nginx-undo", headers=ph)
    _bg(client, sup)
    used = {(m, "/" + u.split("/", 1)[1]) for m, u, _ in sup.calls if u.startswith("supervisor/")}
    assert used and used <= netinfo.SUPERVISOR_PATHS, used - netinfo.SUPERVISOR_PATHS
    assert {("POST", "/addons/core_nginx_proxy/options"), ("POST", "/addons/core_nginx_proxy/restart")} <= used


@pytest.mark.parametrize("method,path", [("GET", "/addons/core_mosquitto/info"), ("POST", "/addons/core_mosquitto/options"),
                                         ("POST", "/addons/core_nginx_proxy/stop"), ("POST", "/addons/core_nginx_proxy/uninstall"),
                                         ("GET", "/addons"), ("POST", "/host/reboot"), ("GET", "/addons/self/options/config"),
                                         ("get", "/addons/core_nginx_proxy/info/../../core_mosquitto/info")])
def test_supervisor_helper_refuses_other_paths(client, sup, method, path):
    fq = client.app.state.fq

    async def call():
        async with netinfo._supervisor(fq.settings) as c:
            return await netinfo._sup(c, method, path)
    with pytest.raises(netinfo.SupervisorPathRefused):
        client.portal.call(call)

    async def raw():                                          # even a direct call on the client is stopped by its hook
        async with netinfo._supervisor(fq.settings) as c:
            return await c.request(method, path)
    with pytest.raises(netinfo.SupervisorPathRefused):
        client.portal.call(raw)
    assert not [c for c in sup.calls if c[1].startswith("supervisor/") and "mosquitto" in c[1] or c[0] == "POST"]

    async def query():
        async with netinfo._supervisor(fq.settings) as c:
            return await c.get("/addons/core_nginx_proxy/info?x=1")
    with pytest.raises(netinfo.SupervisorPathRefused):
        client.portal.call(query)


# ---------------------------------------------------------------- review 1.2.2: Family Quest's own 403, direct access
def test_probe_tells_family_quests_own_refusal_apart(client, sup):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    sup.options["customize"]["active"] = True
    sup.restarted = True
    fq.db.set_setting("trusted_proxies", [ENTRY])
    sup.site_after = (403, "application/json", '{"detail": "Not allowed from this network", "hint": "x"}')
    d = client.get("/api/parent/nginx-status", headers=ph).json()
    assert d["test"] == "refused_by_app" and d["probe"]["detail"] == "Not allowed from this network"
    assert not d["reachable"] and not d["ready"]


def test_setup_needs_direct_access(client, sup, monkeypatch):
    """Without direct access Family Quest refuses the NGINX app (403) – the status warns, the setup refuses."""
    ph, _, _ = setup_family(client)
    _https(client, ph)
    s = client.app.state.fq.settings
    monkeypatch.setattr(s, "ha_enabled", True)
    monkeypatch.setattr(s, "direct_access", False)
    ingress = _via(client, ("172.30.32.2", 1))               # without direct access only ingress comes in
    st = ingress.get("/api/parent/nginx-status", headers=ph).json()
    assert st["direct_off"] is True and "Direct access must be on" in st["direct_message"] and not st["ready"]
    r = ingress.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    assert r.status_code == 400 and "Direct access must be on" in r.json()["detail"]
    assert not [c for c in sup.calls if c[0] == "POST"] and not list(s.share_dir.iterdir())
    monkeypatch.setattr(s, "direct_access", True)
    assert ingress.get("/api/parent/nginx-status", headers=ph).json()["direct_off"] is False


# ---------------------------------------------------------------- review 1.2.2: undo
def test_undo_never_starts_a_stopped_nginx_app(client, sup):
    ph, _, _ = setup_family(client)
    _https(client, ph)
    client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    _bg(client, sup)
    sup.state = "stopped"
    sup.calls.clear()
    r = client.post("/api/parent/nginx-undo", headers=ph).json()
    assert r["result"] == "undone" and r["restarting"] is False and not sup.pending
    assert [c[1] for c in sup.calls if c[0] == "POST"] == ["supervisor/addons/core_nginx_proxy/options"]
    assert sup.options == NGINX_OPTIONS and sup.state == "stopped"


def test_undo_without_changes_does_not_restart(client, sup):
    """Nothing to change in the NGINX app (the parents switched customize off by hand) and no file of ours: no restart."""
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    _bg(client, sup)
    sup.options["customize"]["active"] = False
    (fq.settings.share_dir / "nginx_proxy_default_familyquest.conf").unlink()
    sup.calls.clear()
    r = client.post("/api/parent/nginx-undo", headers=ph).json()
    assert r["restarting"] is False and r["proxy_removed"] and not sup.pending
    assert not [c for c in sup.calls if c[0] == "POST"]


def test_undo_removes_our_block_when_customize_was_on_before(client, sup):
    """customize was already on before the setup: undo leaves it on – but takes our block out of /share and restarts,
    otherwise NGINX would keep passing the path on."""
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    sup.options["customize"]["active"] = True
    d = client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph).json()
    assert not d["steps"]["active"]["changed"] and d["steps"]["file"]["changed"]
    _bg(client, sup)
    f = fq.settings.share_dir / "nginx_proxy_default_familyquest.conf"
    assert f.is_file() and fq.db.get_setting("nginx_undo") == {"file": True, "proxy": True}
    sup.calls.clear()
    r = client.post("/api/parent/nginx-undo", headers=ph).json()
    assert r["file_removed"] and r["restarting"] and r["proxy_removed"] and not f.exists()
    _bg(client, sup)
    assert [c[1] for c in sup.calls if c[0] == "POST"] == ["supervisor/addons/core_nginx_proxy/restart"]
    assert sup.options["customize"]["active"] is True and fq.db.get_setting("trusted_proxies") == []
    # a file of someone else is never removed
    f.write_text("# my own block\n")
    fq.db.set_setting("nginx_undo", {"proxy": True})
    r = client.post("/api/parent/nginx-undo", headers=ph).json()
    assert r["file_removed"] is False and f.read_text() == "# my own block\n" and r["restarting"] is False


def test_undo_keeps_the_trusted_proxy_while_our_block_stays_active(client, sup, monkeypatch):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _https(client, ph)
    sup.options["customize"]["active"] = True
    client.post("/api/parent/nginx-setup", json={"confirm": True}, headers=ph)
    _bg(client, sup)
    monkeypatch.setattr(netinfo, "_remove_our_file", lambda fq: False)        # e.g. /share read-only
    r = client.post("/api/parent/nginx-undo", headers=ph).json()
    assert r["block_active"] is True and r["proxy_removed"] is False and r["restarting"] is False
    assert fq.db.get_setting("trusted_proxies") == [ENTRY] and fq.db.get_setting("nginx_undo") == {"proxy": True}


# ---------------------------------------------------------------- review 1.2.2: save_settings with both at once
def test_settings_networks_and_proxies_checked_against_each_other(client, sup):
    ph, _, _ = setup_family(client)
    fq = client.app.state.fq
    _nginx_at("172.30.33.4")
    nginx = TestClient(client.app, client=NGINX, headers={**ph, "X-Forwarded-For": "192.168.1.5"})
    # trusting NGINX and allowing the home network in one go: this parent is 192.168.1.5 – allowed
    r = nginx.put("/api/parent/settings", json={"trusted_proxies": [ENTRY], "allowed_networks": ["192.168.1.0/24"]})
    assert r.status_code == 200, r.text
    assert fq.db.get_setting("allowed_networks") == ["192.168.1.0/24"] and fq.db.get_setting("trusted_proxies") == [ENTRY]
    # no longer trusting NGINX while only the home network is allowed: this parent would be 172.30.33.4 – refused
    r = nginx.put("/api/parent/settings", json={"trusted_proxies": [], "allowed_networks": ["192.168.1.0/24"]})
    assert r.status_code == 400 and "lock you out" in r.json()["detail"]
    assert fq.db.get_setting("trusted_proxies") == [ENTRY]
    # the other way: new networks that leave out the address the new proxies give
    r = nginx.put("/api/parent/settings", json={"trusted_proxies": [ENTRY], "parent_networks": ["172.30.33.4"]})
    assert r.status_code == 400 and "lock you out" in r.json()["detail"]
    fq.db.set_setting("allowed_networks", [])
