"""«Sign in with Home Assistant» in the app on the direct port (haauth.py, api/haauth.py) and Home Assistant-only parents."""
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from familyquest import haauth
from test_api import setup_family

USERS = {"code-mia": "u-mia", "code-papa": "u-papa", "code-anna": "u-anna", "code-nobody": "u-nobody"}
NAMES = {"u-mia": "Mia", "u-papa": "Papa", "u-anna": "Anna", "u-nobody": "Fremd"}


@pytest.fixture
def fake_ha(monkeypatch):
    """Home Assistant's /auth/token, /auth/revoke and the websocket «auth/current_user» – records what happens."""
    seen = {"token": [], "revoked": [], "access": [], "hosts": []}
    issued = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["hosts"].append(f"{request.url.scheme}://{request.url.netloc.decode()}")
        form = parse_qs(request.content.decode())
        if request.url.path == "/auth/token":
            seen["token"].append({k: v[0] for k, v in form.items()})
            code = form.get("code", [""])[0]
            if form.get("grant_type") != ["authorization_code"] or code not in USERS or not form.get("client_id"):
                return httpx.Response(400, json={"error": "invalid_request"})
            issued[f"acc-{code}"] = USERS[code]
            return httpx.Response(200, json={"access_token": f"acc-{code}", "refresh_token": f"ref-{code}", "token_type": "Bearer", "expires_in": 1800})
        if request.url.path == "/auth/revoke":
            seen["revoked"].append(form["token"][0])
            return httpx.Response(200)
        if request.url.path == "/auth/providers":
            return httpx.Response(200, json={"providers": [{"type": "homeassistant"}]})
        return httpx.Response(404)

    async def current_user(base, access_token):
        seen["access"].append((base, access_token))
        uid = issued[access_token]
        return {"id": uid, "name": NAMES[uid], "is_admin": uid == "u-papa"}

    # the add-on reaches Home Assistant on the Supervisor network (never at an address taken from the request)
    monkeypatch.setenv("FQ_HA_AUTH_INTERNAL", "http://ha-internal:8123")
    monkeypatch.setattr(haauth, "_TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(haauth, "current_user", current_user)
    haauth._used.clear()
    return seen


def _link(client, ph, pid, name, uid, role="kid", **extra):
    r = client.put(f"/api/parent/profiles/{pid}", json={"name": name, "role": role, "ha_user_id": uid, "ha_user_name": name, **extra}, headers=ph)
    assert r.status_code == 200, r.text


def _family(client, on=True):
    ph, mia, leo = setup_family(client)
    papa = next(p for p in client.get("/api/profiles").json() if p["name"] == "Papa")["id"]
    _link(client, ph, mia, "Mia", "u-mia")
    _link(client, ph, papa, "Papa", "u-papa", "parent")
    client.put("/api/parent/settings", json={"ha_app_login": on}, headers=ph)
    return ph, mia, leo, papa


def _flow(client, code):
    r = client.post("/api/ha-auth/start", json={"base": "http://testserver/"})
    assert r.status_code == 200, r.text
    url, nonce = r.json()["url"], r.json()["nonce"]
    q = parse_qs(urlsplit(url).query)
    assert url.startswith("http://testserver:8123/auth/authorize?")
    assert q["client_id"] == ["http://testserver/"] and q["redirect_uri"] == ["http://testserver/ha-auth/callback"]
    assert q["response_type"] == ["code"]
    # Home Assistant sends the browser back: on to the app with code and state
    cb = client.get("/ha-auth/callback", params={"code": code, "state": q["state"][0]}, follow_redirects=False)
    assert cb.status_code == 303 and cb.headers["location"].startswith("../#/ha-auth?")
    back = parse_qs(cb.headers["location"].split("?", 1)[1])
    return client.post("/api/ha-auth/finish", json={"code": back["code"][0], "state": back["state"][0], "nonce": nonce}), q["state"][0], nonce


def test_off_by_default_and_hidden(client, fake_ha):
    ph, mia, leo, papa = _family(client, on=False)
    assert client.get("/api/info").json()["ha_app_login"] is False
    assert client.post("/api/ha-auth/start", json={"base": "http://testserver/"}).status_code == 404
    assert client.post("/api/ha-auth/finish", json={"code": "x", "state": "y", "nonce": "z"}).status_code == 404
    assert client.get("/ha-auth/callback", params={"code": "x"}, follow_redirects=False).status_code == 404
    client.put("/api/parent/settings", json={"ha_app_login": True}, headers=ph)
    assert client.get("/api/info").json()["ha_app_login"] is True
    # inside Home Assistant (ingress) the trusted headers are used instead – not offered there
    ingress = TestClient(client.app, client=("172.30.32.2", 50000))
    assert ingress.get("/api/info").json()["ha_app_login"] is False
    assert ingress.post("/api/ha-auth/start", json={"base": "http://testserver/"}).status_code == 404
    # nobody linked: not offered
    _link(client, ph, mia, "Mia", ""); _link(client, ph, papa, "Papa", "", "parent")
    assert client.get("/api/info").json()["ha_app_login"] is False


def test_kid_signs_in_and_tokens_are_revoked(client, fake_ha):
    ph, mia, leo, papa = _family(client)
    r, _, _ = _flow(client, "code-mia")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["profile"]["id"] == mia and "parent_token" not in d
    assert client.get("/api/me", headers={"X-FQ-Token": d["token"]}).json()["profile"]["name"] == "Mia"
    # a child never gets into the parent area with it
    assert client.get("/api/parent/meta", headers={"X-FQ-Parent": d["token"]}).status_code == 401
    # the exchange was done server side with the app as client_id; the Home Assistant tokens were revoked right away
    assert fake_ha["token"][-1] == {"grant_type": "authorization_code", "code": "code-mia", "client_id": "http://testserver/"}
    assert fake_ha["revoked"] == ["ref-code-mia"]
    # … and not kept anywhere
    db = client.app.state.fq.db
    dump = "\n".join(str(tuple(r)) for t in ("setting", "profile", "login_log") for r in db.q(f"SELECT * FROM {t}"))
    assert "acc-code-mia" not in dump and "ref-code-mia" not in dump
    assert db.val("SELECT COUNT(*) FROM login_log WHERE profile_id=? AND ok=1", mia, default=0) >= 1


def test_linked_kid_always_can(client, fake_ha):
    _family(client)
    client.app.state.fq.db.set_setting("kid_ha_login", False)      # the former switch (still stored) changes nothing
    r, _, _ = _flow(client, "code-mia")
    assert r.status_code == 200 and r.json()["profile"]["name"] == "Mia"


def test_parent_gets_the_app_login_like_with_the_pin(client, fake_ha):
    ph, mia, leo, papa = _family(client)
    d = _flow(client, "code-papa")[0].json()
    assert d["profile"]["id"] == papa and d["parent_token"]
    assert client.get("/api/me", headers={"X-FQ-Token": d["token"]}).json()["profile"]["name"] == "Papa"
    # parent area only in Home Assistant: no parent token, the parent area stays closed on this port
    client.app.state.fq.db.set_setting("parent_ha_only", True)
    d = _flow(client, "code-papa")[0].json()
    assert "parent_token" not in d and d["token"]
    assert client.get("/api/parent/meta", headers={"X-FQ-Parent": ph["X-FQ-Parent"]}).status_code == 403


def test_unlinked_user_and_bad_codes(client, fake_ha):
    _family(client)
    r = _flow(client, "code-nobody")[0]
    assert r.status_code == 403 and r.json()["detail"] == "Your Home Assistant user is not linked with a profile – ask your parents"
    r = _flow(client, "code-wrong")[0]
    assert r.status_code == 403 and "did not accept" in r.json()["detail"]
    db = client.app.state.fq.db
    assert db.val("SELECT COUNT(*) FROM login_log WHERE ok=0", default=0) >= 2


def test_state_checks(client, fake_ha):
    _family(client)
    _, state, nonce = _flow(client, "code-mia")
    # used once only
    assert client.post("/api/ha-auth/finish", json={"code": "code-mia", "state": state, "nonce": nonce}).status_code == 403
    # another tab / device without the nonce cannot finish somebody else's flow
    r = client.post("/api/ha-auth/start", json={"base": "http://testserver/"}).json()
    st = parse_qs(urlsplit(r["url"]).query)["state"][0]
    assert client.post("/api/ha-auth/finish", json={"code": "code-mia", "state": st, "nonce": "guess"}).status_code == 403
    assert client.post("/api/ha-auth/finish", json={"code": "code-mia", "state": st + "x", "nonce": r["nonce"]}).status_code == 403
    # expired
    fq = client.app.state.fq
    old = haauth._serializer(fq)
    import time as _t
    real = _t.time
    try:
        _t.time = lambda: real() - haauth.STATE_MAX_AGE - 5
        s2, n2 = haauth.make_state(fq, "http://testserver/", "http://testserver:8123")
    finally:
        _t.time = real
    assert old.loads(s2)                     # signed fine …
    r2 = client.post("/api/ha-auth/finish", json={"code": "code-mia", "state": s2, "nonce": n2})
    assert r2.status_code == 403 and "too long" in r2.json()["detail"]
    # an app address of another host is refused
    assert client.post("/api/ha-auth/start", json={"base": "http://evil.example/"}).status_code == 400
    assert client.post("/api/ha-auth/start", json={"base": "javascript:alert(1)//"}).status_code == 400


def test_address_setting_and_test(client, fake_ha):
    ph, *_ = _family(client)
    assert client.put("/api/parent/settings", json={"ha_app_login_url": "ftp://x"}, headers=ph).status_code == 400
    assert client.put("/api/parent/settings", json={"ha_app_login": "yes"}, headers=ph).status_code == 400
    r = client.put("/api/parent/settings", json={"ha_app_login_url": "https://ha.example.org:8443/"}, headers=ph)
    assert r.status_code == 200 and r.json()["ha_app_login_url"] == "https://ha.example.org:8443"
    url = client.post("/api/ha-auth/start", json={"base": "http://testserver/"}).json()["url"]
    assert url.startswith("https://ha.example.org:8443/auth/authorize?")
    st = client.get("/api/parent/ha-app-login", headers=ph).json()
    assert st["on"] and st["url"] == "https://ha.example.org:8443" and {p["name"] for p in st["linked"]} == {"Mia", "Papa"}
    assert client.post("/api/parent/ha-app-login/test", json={"url": ""}, headers=ph).json() == {"url": "https://ha.example.org:8443", "server": True}
    client.put("/api/parent/settings", json={"ha_app_login_url": ""}, headers=ph)
    assert client.get("/api/parent/ha-app-login", headers=ph).json()["auto"] == "http://testserver:8123"
    assert client.get("/api/parent/ha-app-login").status_code == 401


def test_parent_without_pin_is_listed_with_ha_login(client, fake_ha):
    ph, mia, leo, papa = _family(client)
    # Anna: parent with only a Home Assistant user (no PIN)
    r = client.post("/api/parent/profiles", json={"name": "Anna", "role": "parent", "ha_user_id": "u-anna", "ha_user_name": "Anna"}, headers=ph)
    assert r.status_code == 200, r.text
    anna = r.json()["id"]
    prof = {p["name"]: p for p in client.get("/api/profiles").json()}
    assert prof["Anna"]["ha_login"] and not prof["Anna"]["has_pin"]
    assert prof["Papa"]["ha_login"] and prof["Papa"]["has_pin"] and prof["Mia"]["ha_login"] and "ha_login" not in prof["Leo"]
    # a PIN login is still impossible for her
    assert client.post("/api/login", json={"profile_id": anna}).status_code == 403
    assert _flow(client, "code-anna")[0].json()["profile"]["id"] == anna
    # feature off: hidden again like before
    client.put("/api/parent/settings", json={"ha_app_login": False}, headers=ph)
    assert "Anna" not in {p["name"] for p in client.get("/api/profiles").json()}
    assert all("ha_login" not in p for p in client.get("/api/profiles").json())


def test_setup_without_pin_only_through_home_assistant(client):
    assert client.post("/api/setup", json={"name": "Papa"}).status_code == 400
    assert client.post("/api/setup", json={"name": "Papa", "pin": "12"}).status_code == 400
    ingress = TestClient(client.app, client=("172.30.32.2", 50000))
    hdr = {"X-Remote-User-Id": "u-papa", "X-Remote-User-Name": "papa", "X-Remote-User-Display-Name": "Papa"}
    assert ingress.post("/api/setup", json={"name": "Papa"}).status_code == 400          # ingress, but no user
    r = ingress.post("/api/setup", json={"name": "Papa"}, headers=hdr)
    assert r.status_code == 200, r.text
    assert not r.json()["profile"]["has_pin"]
    ph = {"X-FQ-Parent": r.json()["parent_token"]}
    me = next(p for p in ingress.get("/api/parent/profiles", headers={**ph, **hdr}).json() if p["name"] == "Papa")
    assert me["settings"]["ha_user_id"] == "u-papa"
    # the parent area opens with the Home Assistant user; the PIN login has nobody to match
    assert ingress.post("/api/parent/ha-login", headers=hdr).json()["parent_token"]
    assert client.post("/api/parent/login", json={"pin": "0000"}).status_code == 403
    # unlinking without a PIN would lock this parent out
    assert ingress.post("/api/parent/ha-link", json={"on": False}, headers={**ph, **hdr}).status_code == 400
    # a PIN added later in the profile works
    pid = me["id"]
    r = client.put(f"/api/parent/profiles/{pid}", json={"name": "Papa", "role": "parent", "pin": "4321"}, headers=ph)
    assert r.status_code == 200, r.text
    assert client.post("/api/parent/login", json={"pin": "4321"}).status_code == 200


def test_kid_without_pin_linked_signs_in_only_with_home_assistant(client, fake_ha):
    ph, mia, leo, papa = _family(client)
    assert client.post("/api/login", json={"profile_id": leo}).status_code == 200          # not linked: as before
    _link(client, ph, leo, "Leo", "u-leo")
    assert client.post("/api/login", json={"profile_id": leo}).status_code == 403
    assert next(p for p in client.get("/api/profiles").json() if p["id"] == leo)["ha_login"]
    client.put("/api/parent/settings", json={"ha_app_login": False}, headers=ph)
    assert client.post("/api/login", json={"profile_id": leo}).status_code == 403          # feature off: still no PIN-less login


def test_linked_kid_without_pin_never_logs_in_pinless_on_the_app_port(client):
    """A child without PIN but with a Home Assistant user: only the Home Assistant login – also with the sign-in off."""
    from test_api import setup_family
    ph, mia, _ = setup_family(client)
    client.put(f"/api/parent/profiles/{mia}", json={"name": "Mia", "role": "kid", "ha_user_id": "u-mia", "ha_user_name": "Mia", "pin": ""}, headers=ph)
    fq = client.app.state.fq
    fq.db.x("UPDATE profile SET pin_hash=NULL WHERE id=?", mia)
    for on in (True, False):
        fq.db.set_setting("ha_app_login", on)
        assert client.post("/api/login", json={"profile_id": mia, "pin": ""}).status_code == 403


def test_never_exchanges_at_an_address_from_the_request(client, fake_ha, monkeypatch):
    """C1: a child points Host / base at its own fake Home Assistant – the code is still only exchanged (and the user
    only read) at the internal address or the address the parents entered; without either the sign-in is refused."""
    ph, mia, leo, papa = _family(client)
    fq = client.app.state.fq
    evil = TestClient(client.app, base_url="http://192.168.1.66:8151")
    r = evil.post("/api/ha-auth/start", json={"base": "http://192.168.1.66:8151/"})
    assert r.status_code == 200, r.text
    url, nonce = r.json()["url"], r.json()["nonce"]
    assert url.startswith("http://192.168.1.66:8123/auth/authorize?")           # only the browser goes there
    state = parse_qs(urlsplit(url).query)["state"][0]
    r = evil.post("/api/ha-auth/finish", json={"code": "code-papa", "state": state, "nonce": nonce})
    assert r.status_code == 200, r.text
    assert fake_ha["hosts"] and set(fake_ha["hosts"]) == {"http://ha-internal:8123"}
    assert {b for b, _ in fake_ha["access"]} == {"http://ha-internal:8123"}
    # no internal address (standalone, or Home Assistant does https) and no address entered: refused, nothing asked
    monkeypatch.delenv("FQ_HA_AUTH_INTERNAL")
    fake_ha["hosts"].clear()
    r = evil.post("/api/ha-auth/start", json={"base": "http://192.168.1.66:8151/"})
    assert r.status_code == 409 and r.json()["detail"] == haauth.NO_SERVER
    state, nonce = haauth.make_state(fq, "http://192.168.1.66:8151/", "http://192.168.1.66:8123")   # a state from before
    r = evil.post("/api/ha-auth/finish", json={"code": "code-papa", "state": state, "nonce": nonce})
    assert r.status_code == 403 and r.json()["detail"] == haauth.NO_SERVER and "parent_token" not in r.json()
    assert fake_ha["hosts"] == []
    assert client.get("/api/parent/ha-app-login", headers=ph).json()["server_known"] is False
    # the parents enter the address: only that one is asked
    client.put("/api/parent/settings", json={"ha_app_login_url": "https://ha.example.org:8443"}, headers=ph)
    assert client.get("/api/parent/ha-app-login", headers=ph).json()["server_known"] is True
    r = evil.post("/api/ha-auth/start", json={"base": "http://192.168.1.66:8151/"})
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
    assert evil.post("/api/ha-auth/finish", json={"code": "code-mia", "state": state, "nonce": r.json()["nonce"]}).status_code == 200
    assert set(fake_ha["hosts"]) == {"https://ha.example.org:8443"}


def test_behind_https_proxy_the_login_is_the_same_origin(fake_ha):
    """Behind the NGINX app (https://ha.yota.ch/familyquest-beta/) Home Assistant is at the root of the same origin –
    never http on port 8123 (Safari: «no secure connection»). The code is still only exchanged internally."""
    import asyncio
    from fastapi.testclient import TestClient
    from familyquest.main import create_app
    from familyquest.settings import BUILTIN_PACKS, Settings
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        s = Settings(data_dir=pathlib.Path(d), packs_dirs=[BUILTIN_PACKS], ha_enabled=False, ha_url="", ha_token=None,
                     secret=b"x" * 32, version="test", direct_access=True)
        with TestClient(create_app(s), base_url="https://ha.yota.ch") as c:
            fq = c.app.state.fq
            run = lambda co: asyncio.run(co)
            assert run(haauth.browser_base(fq, "https://ha.yota.ch/familyquest-beta/")) == "https://ha.yota.ch"
            assert run(haauth.browser_base(fq, "http://192.168.35.35:8098/")) == "http://192.168.35.35:8123"
            fq.db.set_setting("public_url", "http://fq.home.arpa/familyquest/")
            assert run(haauth.browser_base(fq, "http://fq.home.arpa/familyquest/")) == "http://fq.home.arpa"
            fq.db.set_setting("ha_app_login_url", "https://ha.example.org")        # the parents' address still wins
            assert run(haauth.browser_base(fq, "https://ha.yota.ch/familyquest-beta/")) == "https://ha.example.org"
            assert "https://ha.yota.ch" not in run(haauth.server_bases(fq))      # never an address from the request


def test_auto_address_behind_nginx_is_the_https_domain(client, fake_ha):
    """Behind the NGINX app uvicorn only sees http (no proxy headers): the automatic Home Assistant address and the test
    must come from the App URL – https://<domain>, never http://<domain>:8123."""
    from familyquest import netinfo
    ph, *_ = _family(client)
    fq = client.app.state.fq
    fq.db.set_setting("public_url", "https://ha.example.org/familyquest/")
    fq.db.set_setting("trusted_proxies", [netinfo.NGINX_PROXY])
    netinfo._NGINX_IPS.update(ips=["172.30.33.4"], at=netinfo._now())
    try:
        nginx = TestClient(client.app, client=("172.30.33.4", 4000), base_url="http://ha.example.org",
                           headers={**ph, "X-Forwarded-For": "192.168.1.5", "X-Forwarded-Proto": "https"})
        assert nginx.get("/api/parent/ha-app-login").json()["auto"] == "https://ha.example.org"
        assert nginx.post("/api/parent/ha-app-login/test", json={"url": ""}).json()["url"] == "https://ha.example.org"
        # not trusted (yet), but the Host is the one of the App URL: the same
        fq.db.set_setting("trusted_proxies", [])
        nginx.headers.pop("X-Forwarded-For")
        assert nginx.get("/api/parent/ha-app-login").json()["auto"] == "https://ha.example.org"
        assert nginx.post("/api/parent/ha-app-login/test", json={"url": ""}).json()["url"] == "https://ha.example.org"
        # the direct port in the home network: Home Assistant on its own port, as before
        assert client.get("/api/parent/ha-app-login", headers=ph).json()["auto"] == "http://testserver:8123"
        assert client.post("/api/parent/ha-app-login/test", json={"url": ""}, headers=ph).json()["url"] == "http://testserver:8123"
    finally:
        netinfo._NGINX_IPS.update(ips=[], at=None)
