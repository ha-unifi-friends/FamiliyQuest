"""How devices reach the app directly (QR codes for tablets, kiosk dashboard, game guests): the direct access in the
home network (http://<HA-IP>:<port>/) or the public address the parents set (e.g. https://ha.example.org/familyquest/
behind the NGINX app of Home Assistant) – and the NGINX help for that (nginx_snippet)."""
from __future__ import annotations

import asyncio
import fnmatch
import ipaddress
import json
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import netfilter
from .i18n import _t

INTERNAL_PORT = 8099                    # the port of the app inside the Home Assistant network (ingress_port)
NGINX_FILE = "nginx_proxy_default_familyquest.conf"     # the NGINX app includes /share/nginx_proxy_default*.conf
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_URL_PATH = re.compile(r"/(?:[A-Za-z0-9._~-]+/)*")      # only plain path parts: the path also goes into the NGINX file


async def home_access(s) -> dict:
    """Is direct access on, which host port is mapped to 8099 and which IP has Home Assistant (Supervisor API)."""
    port, ips, nets, hostname = None, [], [], None
    if s.ha_token:
        base = os.environ.get("FQ_SUPERVISOR_URL", "http://supervisor")
        async with httpx.AsyncClient(base_url=base, timeout=3, headers={"Authorization": f"Bearer {s.ha_token}"}) as c:
            try:
                info = (await c.get("/addons/self/info")).json().get("data") or {}
                port = (info.get("network") or {}).get("8099/tcp")
                h = str(info.get("hostname") or "").lower()        # the name of the app in the Home Assistant network
                hostname = h if _HOSTNAME.fullmatch(h) else None
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
            try:
                net = (await c.get("/network/info")).json().get("data") or {}
                for itf in net.get("interfaces") or []:
                    for addr in ((itf.get("ipv4") or {}).get("address") or []):
                        ip = str(addr).split("/")[0]
                        (ips.insert(0, ip) if itf.get("primary") else ips.append(ip))
                        try:                                        # 192.168.1.10/24 → the home network 192.168.1.0/24
                            n = str(ipaddress.ip_interface(str(addr)).network)
                            if "/" in str(addr) and n not in nets:
                                (nets.insert(0, n) if itf.get("primary") else nets.append(n))
                        except ValueError:
                            pass
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
    from .settings import default_port
    return {"enabled": s.direct_access, "port": port, "default_port": default_port(), "ips": ips, "networks": nets,
            "hostname": hostname}


def clean_public_url(v) -> str:
    """The public address of the app as the parents enter it: "" (automatic) or http(s)://host[:port]/path/ – no user
    or password, no query or fragment, the path ends with «/». Raises ValueError with the text for the parents."""
    v = str(v or "").strip()
    if not v:
        return ""
    bad = ValueError(_t("Address: e.g. https://ha.example.org/familyquest/"))
    if len(v) > 300 or any(c.isspace() or ord(c) < 32 for c in v):
        raise bad
    p = urlsplit(v)
    try:
        port = p.port
    except ValueError:
        raise bad from None
    if p.scheme.lower() not in ("http", "https") or not p.hostname or p.username is not None or p.password is not None \
            or p.query or p.fragment or "?" in v or "#" in v or "@" in p.netloc:
        raise bad
    host = p.hostname.lower()
    try:
        ip = ipaddress.ip_address(host)
        host = f"[{ip}]" if ip.version == 6 else str(ip)
    except ValueError:
        if not all(_HOSTNAME.fullmatch(x) for x in host.rstrip(".").split(".")):
            raise bad from None
    path = p.path or "/"
    if not path.endswith("/"):
        path += "/"
    if not _URL_PATH.fullmatch(path) or any(x in (".", "..") for x in path.split("/")):
        raise bad
    return f"{p.scheme.lower()}://{host}{f':{port}' if port is not None else ''}{path}"


def direct_base(acc: dict) -> str | None:
    """http://<HA-IP>:<port>/ of the direct access, None when the address or port is unknown."""
    ip = (acc.get("ips") or [None])[0]
    port = acc.get("port") or acc.get("default_port")
    if not ip or not port:
        return None
    return f"http://{f'[{ip}]' if ':' in ip else ip}:{port}/"


def app_base(fq, acc: dict | None = None) -> str | None:
    """Where links, QR codes and posters point to: the public address the parents set, else the direct access."""
    return fq.db.get_setting("public_url") or (direct_base(acc) if acc else None)


def share_dir(s) -> Path:
    """Home Assistant's /share folder (mapped into the app) – in development next to the data folder or FQ_SHARE_DIR."""
    if (env := os.environ.get("FQ_SHARE_DIR")):
        return Path(env)
    if getattr(s, "share_dir", None):
        return Path(s.share_dir)
    return Path("/share") if Path(s.data_dir) == Path("/data") else Path(s.data_dir).parent / "share"


def nginx_names(s) -> tuple[str, str]:
    """The NGINX file and the default path of this channel, so stable, beta and dev can run side by side behind the
    same NGINX app: nginx_proxy_default_familyquest[_beta|_dev].conf (all picked up by its nginx_proxy_default*.conf)
    and /familyquest[-beta|-dev]/ – «location /familyquest/» does not match /familyquest-beta/ (the slash)."""
    from .channel import release
    ch = release(getattr(s, "entity_prefix", "") or "")
    if ch == "stable":
        return NGINX_FILE, "/familyquest/"
    return f"nginx_proxy_default_familyquest_{ch}.conf", f"/familyquest-{ch}/"


# who may come in through NGINX when the parents set no allowed networks: every private range – a home network with
# VLANs (e.g. phones in 192.168.10.x, Home Assistant in 192.168.35.x) is common, Home Assistant's own subnet is too
# narrow – and fc00::/7 for the IPv6 ULA addresses (fd…) of the devices. Never the internet.
PRIVATE_NETS = ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12", "fc00::/7"]


def _nginx_allow(networks: list[str]) -> list[str]:
    """allow lines for NGINX from the network lists, IPv4 and IPv6 (a range becomes its CIDR blocks). A network that
    is the whole internet (0.0.0.0/0, ::/0) is left out – the block is for the home network only."""
    out = []
    for n in networks:
        try:
            n = str(n).strip()
            if "-" in n:
                a, b = (ipaddress.ip_address(x.strip()) for x in n.split("-", 1))
                nets = list(ipaddress.summarize_address_range(a, b))
            else:
                nets = [ipaddress.ip_network(n, strict=False)]
        except (ValueError, TypeError):
            continue
        out += [str(x) for x in nets if x.prefixlen > 0]
    return list(dict.fromkeys(out))


def nginx_allow(fq) -> tuple[list[str], str]:
    """Who the NGINX block lets in, and from where: the app's own allowed networks («allowed»), else every private
    network («private»)."""
    own = _nginx_allow(fq.db.get_setting("allowed_networks") or [])
    return (own, "allowed") if own else (list(PRIVATE_NETS), "private")


def nginx_snippet(fq, acc: dict) -> dict:
    """The location block for the NGINX app of Home Assistant (customize: /share/nginx_proxy_default_familyquest.conf,
    beta and dev their own file – nginx_names): the path of the public address, the app by its host name in the Home Assistant network (internal port 8099), the
    forwarded headers Family Quest reads from trusted proxies, WebSockets – and allow/deny for the home network only
    (whoever reaches the app is then only stopped by the PIN of the profiles)."""
    file, default_path = nginx_names(fq.settings)
    url = fq.db.get_setting("public_url") or ""
    path = urlsplit(url).path if url else ""
    if not path or path == "/":
        path = default_path
    prefix = path.rstrip("/")
    target = f"{acc['hostname']}:{INTERNAL_PORT}" if acc.get("hostname") else (
        f"{acc['ips'][0]}:{acc.get('port') or INTERNAL_PORT}" if acc.get("ips") else f"127.0.0.1:{INTERNAL_PORT}")
    nets, source = nginx_allow(fq)
    lines = ["# Family Quest behind the NGINX app of Home Assistant – made by Family Quest",
             "# (parent area › Settings › Link for tablets and phones). Only the home network may come in:",
             "# Family Quest is then only protected by the PIN of the profiles.",
             f"location = {prefix} {{",
             f"    return 301 {path};",
             "}",
             f"location {path} {{",
             *[f"    allow {n};" for n in nets],
             "    deny all;",
             "",
             f"    proxy_pass http://{target}/;",
             "    proxy_http_version 1.1;",
             "    proxy_set_header Host $host;",
             "    proxy_set_header X-Real-IP $remote_addr;",
             "    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
             "    proxy_set_header X-Forwarded-Proto $scheme;",
             "    proxy_set_header X-Forwarded-Host $host;",
             f"    proxy_set_header X-Forwarded-Prefix {prefix};",
             "    proxy_set_header Upgrade $http_upgrade;",
             "    proxy_set_header Connection \"upgrade\";",
             "    proxy_read_timeout 1h;",
             "    proxy_buffering off;",
             "    client_max_body_size 512m;",
             "}", ""]
    return {"text": "\n".join(lines), "path": path, "target": target, "networks": nets, "source": source,
            "file": file, "default_path": default_path}


_PANEL: dict = {}


async def ha_panel(s) -> dict:
    """Where the Family Quest panel is in Home Assistant: add-on slug plus HA port and https – the browser adds its own host
    (http://<host>:8123/app/<slug>, older HA /hassio/ingress/<slug> – works for every user and leads to the HA login first). Asked once from the Supervisor and kept."""
    if _PANEL or not s.ha_token:
        return dict(_PANEL)
    base = os.environ.get("FQ_SUPERVISOR_URL", "http://supervisor")
    async with httpx.AsyncClient(base_url=base, timeout=3, headers={"Authorization": f"Bearer {s.ha_token}"}) as c:
        try:
            info = (await c.get("/addons/self/info")).json().get("data") or {}
            core = (await c.get("/core/info")).json().get("data") or {}
        except (httpx.HTTPError, ValueError):
            return {}
    if info.get("slug"):
        _PANEL.update(slug=info["slug"], port=int(core.get("port") or 8123), ssl=bool(core.get("ssl")))
    return dict(_PANEL)


async def update_info(s) -> dict:
    """Installed and newest known version of this add-on (Supervisor store) – not cached, the store may have refreshed."""
    if not s.ha_token:
        return {}
    base = os.environ.get("FQ_SUPERVISOR_URL", "http://supervisor")
    async with httpx.AsyncClient(base_url=base, timeout=5, headers={"Authorization": f"Bearer {s.ha_token}"}) as c:
        try:
            info = (await c.get("/addons/self/info")).json().get("data") or {}
        except (httpx.HTTPError, ValueError):
            return {}
    return {"version": info.get("version"), "latest": info.get("version_latest"),
            "update": bool(info.get("update_available"))}


# ---------------------------------------------------------------- the NGINX app: status, automatic setup, undo
# Only through the Supervisor API, only the NGINX app (core_nginx_proxy) and only its option customize.active – never
# domain, certificate, key, Cloudflare or HSTS, never another app. Reading works with the normal role of the app,
# changing needs hassio_role: manager (config.yaml) – without it the Supervisor answers 403.
log = logging.getLogger("familyquest.netinfo")

NGINX_SLUG = "core_nginx_proxy"
NGINX_LINK = f"/hassio/addon/{NGINX_SLUG}/info"          # the NGINX app in Home Assistant (install / configure)
NGINX_HOST = "core-nginx-proxy"                          # its name in the Home Assistant network (slug, - for _)
NGINX_MARK = "# Family Quest behind the NGINX app of Home Assistant"   # first line of our block: the file is ours
# {"active": <before>, "default": {"absent", "value"}, "proxy": true} – what the setup changed, for «Undo»
UNDO_KEY = "nginx_undo"
_TRANSPORT = None                                        # tests: an httpx.MockTransport for Supervisor and probes
_SLEEP = asyncio.sleep                                   # tests: no waiting
RESTART_DELAY = 1.0     # seconds between the answer of setup/undo and the restart: the answer must reach the browser first
_JOBS: dict[int, dict] = {}                              # the restart running in the background, per app (id of fq)
_TASKS: set = set()                                      # strong references: a task without one may be collected
STANDARD_DEFAULT = "nginx_proxy_default*.conf"           # the NGINX app's own customize.default
WAIT_START = 30                                          # seconds the NGINX app may take to start after a restart


class SupervisorError(Exception):
    """The Supervisor refused or did not answer: kind «forbidden» (no manager role), «unavailable» or «error»."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind
        self.message = message


def supervisor_message(e: SupervisorError) -> str:
    if e.kind == "forbidden":
        return _t("The app needs the manager role – update the app")
    if e.kind == "unavailable":
        return _t("The Supervisor of Home Assistant cannot be reached")
    return _t("The Supervisor refused: {0}").replace("{0}", e.message or "?")


def _supervisor(s, timeout: float = 10) -> httpx.AsyncClient:
    if not s.ha_token:
        raise SupervisorError("unavailable")
    return httpx.AsyncClient(base_url=os.environ.get("FQ_SUPERVISOR_URL", "http://supervisor"), timeout=timeout,
                             headers={"Authorization": f"Bearer {s.ha_token}"}, transport=_TRANSPORT, trust_env=False)


async def _sup(c: httpx.AsyncClient, method: str, path: str, body: dict | None = None) -> dict:
    try:
        r = await c.request(method, path, json=body)
    except httpx.HTTPError:
        raise SupervisorError("unavailable") from None
    try:
        data = r.json()
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    if r.status_code in (401, 403):
        raise SupervisorError("forbidden", str(data.get("message") or ""))
    if r.status_code >= 400 or data.get("result") == "error":
        raise SupervisorError("error", str(data.get("message") or f"HTTP {r.status_code}"))
    return data.get("data") if isinstance(data.get("data"), dict) else {}


async def _nginx_info(c: httpx.AsyncClient) -> dict | None:
    """The NGINX app's info, None when it is not installed (the Supervisor answers 400/404 or without a version)."""
    try:
        info = await _sup(c, "GET", f"/addons/{NGINX_SLUG}/info")
    except SupervisorError as e:
        if e.kind == "error":            # «Addon is not installed» / unknown app
            return None
        raise
    if not info.get("version") or info.get("installed") is False:
        return None
    return info


def _is_https_app(url: str) -> bool:
    p = urlsplit(url or "")
    return p.scheme == "https" and bool(p.hostname) and not re.search(r"(^|\.)nabu\.casa\.?$", p.hostname or "", re.I)


def classify_probe(status: int | None, body: bytes | str | None, ctype: str = "", version: str | None = None) -> dict:
    """What an answer of <App URL>api/info tells: ok (Family Quest answers – this one), active (NGINX handles the path
    and refuses this address: its allow/deny – the app is not in the home network), not_active (Home Assistant, 404,
    another page: the block is not in use), unreachable (no answer at all)."""
    if status is None:
        return {"state": "unreachable", "status": None}
    if status == 200 and "json" in (ctype or "").lower():
        try:
            d = json.loads(body or b"")
        except ValueError:
            d = None
        if isinstance(d, dict) and "version" in d and "setup_needed" in d:
            if version is None or d.get("version") == version:
                return {"state": "ok", "status": 200}
            return {"state": "not_active", "status": 200, "other": str(d.get("version"))}   # another Family Quest answers
    if status == 403:
        return {"state": "active", "status": 403}
    return {"state": "not_active", "status": status}


async def _probe(url: str, version: str | None, host: str | None = None, sni: str | None = None) -> dict:
    """GET <url>api/info, short, no redirects. With `host`: through the Home Assistant network to the NGINX app itself
    (core-nginx-proxy:443, Host and TLS name = the domain – its certificate is checked for the domain)."""
    target = url + "api/info"
    kw: dict = {}
    if host:
        p = urlsplit(url)
        target = f"https://{host}{p.path}api/info"
        kw = {"headers": {"Host": p.netloc}, "extensions": {"sni_hostname": sni or p.hostname}}
    try:
        async with httpx.AsyncClient(timeout=4, follow_redirects=False, transport=_TRANSPORT, trust_env=False) as c:
            r = await c.get(target, **kw)
            return {**classify_probe(r.status_code, r.content[:20000], r.headers.get("content-type", ""), version),
                    "url": url + "api/info"}
    except (httpx.HTTPError, OSError, ValueError) as e:
        return {"state": "unreachable", "status": None, "url": url + "api/info", "error": type(e).__name__}


async def probe(fq) -> dict:
    """The test of the App URL: from the app to the address (as a phone would), and – when that finds nothing – through
    the Home Assistant network straight to the NGINX app (the own domain is often not reachable from inside)."""
    url = fq.db.get_setting("public_url") or ""
    if not url:
        return {"state": "none"}
    ver = fq.settings.version
    out = await _probe(url, ver)
    if out["state"] == "unreachable" and _is_https_app(url):
        inner = await _probe(url, ver, host=NGINX_HOST)
        out["internal"] = inner
        if inner["state"] != "unreachable":
            out = {**inner, "via": "internal", "internal": dict(inner), "public": "unreachable"}
    return out


def _file_state(fq, acc: dict) -> dict:
    out = nginx_snippet(fq, acc)
    folder = share_dir(fq.settings)
    f = folder / out["file"]
    text = _read(f) if f.is_file() else None
    return {"snippet": out, "share": str(folder), "file": out["file"], "file_exists": f.is_file(),
            "file_current": text == out["text"], "file_ours": bool(text and text.startswith(NGINX_MARK))}


def _read(f: Path) -> str | None:
    try:
        return f.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


class FileRefused(Exception):
    """Writing the NGINX file is not possible (code 400) or needs overwrite (code 409)."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def write_snippet(fq, out: dict, overwrite: bool) -> dict:
    """Writes the block (nginx_snippet) to its file in /share – an existing different file only with overwrite, never
    a symlink or another kind of file; atomic (tmp + replace)."""
    folder = share_dir(fq.settings)
    f = folder / out["file"]
    if not folder.is_dir():
        raise FileRefused(400, _t("The /share folder of Home Assistant is not available"))
    if f.is_symlink() or (f.exists() and not f.is_file()):
        raise FileRefused(400, _t("The file cannot be written"))
    if f.is_file():
        if _read(f) == out["text"]:
            return {"ok": True, "path": str(f), "written": False}
        if not overwrite:
            raise FileRefused(409, _t("The file exists already – overwrite it?"))
    tmp = folder / (out["file"] + ".tmp")
    try:
        tmp.unlink(missing_ok=True)
        tmp.write_text(out["text"], encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise FileRefused(400, _t("The file cannot be written")) from None
    return {"ok": True, "path": str(f), "written": True}


def proxy_trusted(fq) -> bool:
    """Are the NGINX app's addresses (the whole Home Assistant network 172.30.32.0/23) among the trusted proxies? Without
    it Family Quest only sees the NGINX app's own address – the network filter then blocks everybody behind it."""
    want = ipaddress.ip_network(netfilter.SUPERVISOR_NET)
    for n in fq.db.get_setting("trusted_proxies") or []:
        try:
            if "-" in str(n):
                a, b = (ipaddress.ip_address(x.strip()) for x in str(n).split("-", 1))
                if a.version == 4 and a <= want[0] and want[-1] <= b:
                    return True
            elif want.subnet_of(ipaddress.ip_network(str(n), strict=False)):
                return True
        except (ValueError, TypeError):
            continue
    return False


def restart_job(fq) -> dict | None:
    """The restart of the NGINX app that setup / undo started in the background (None: none since the app started)."""
    return _JOBS.get(id(fq))


def _spawn(coro) -> None:
    t = asyncio.get_running_loop().create_task(coro)
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)


_SPAWN = _spawn                                          # tests: collect the coroutine and run it when they want


async def _restart_later(fq, state: str | None, who: str, what: str) -> None:
    """The restart after the answer: the parent area itself may come through NGINX (e.g. https://ha.example.org/…) –
    restarting it inside the request cut that very request («Load failed»). Waits until the app runs and answers."""
    job = _JOBS[id(fq)]
    try:
        await _SLEEP(RESTART_DELAY)
        async with _supervisor(fq.settings, timeout=90) as c:
            job["state"] = await _restart(c, state)
        log.info("HTTPS %s (%s): NGINX app restarted (%s)", what, who or "parent", job["state"])
        if job["state"] == "started" and what == "setup":
            job["probe"] = await _probe_after_start(fq)
    except SupervisorError as e:
        job["error"] = supervisor_message(e)
        log.warning("HTTPS %s (%s): restart of the NGINX app failed: %s", what, who or "parent", job["error"])
    except Exception as e:  # noqa: BLE001 – the job must always end, the parents wait for it
        job["error"] = type(e).__name__
        log.exception("HTTPS %s: restart of the NGINX app failed", what)
    finally:
        job["running"] = False


def _schedule_restart(fq, state: str | None, who: str, what: str) -> None:
    _JOBS[id(fq)] = {"running": True, "what": what, "state": None, "error": None}
    _SPAWN(_restart_later(fq, state, who, what))


def _busy(fq) -> None:
    job = restart_job(fq)
    if job and job.get("running"):
        raise FileRefused(409, _t("The NGINX app is restarting right now – wait a moment"))


def _default_matches(default: str, file: str) -> bool:
    """Does customize.default of the NGINX app include our file (it is a glob in /share, e.g. nginx_proxy_default*.conf)?"""
    return any(fnmatch.fnmatchcase(file, g.strip().removeprefix("/share/")) for g in str(default or "").split() if g.strip())


async def nginx_status(fq, with_probe: bool = True) -> dict:
    """Everything the HTTPS setup shows: the App URL, our file in /share, the NGINX app (installed, running, version,
    domain, customize) and the test of the address. Never changes anything."""
    s = fq.settings
    url = fq.db.get_setting("public_url") or ""
    host = (urlsplit(url).hostname or "").lower()
    acc = await home_access(s)
    fs = _file_state(fq, acc)
    out = {"public_url": url, "host": host, "https": _is_https_app(url), "nabu": bool(re.search(r"(^|\.)nabu\.casa\.?$", host)),
           "file": fs["file"], "share": fs["share"], "file_exists": fs["file_exists"], "file_current": fs["file_current"],
           "file_ours": fs["file_ours"], "path": fs["snippet"]["path"], "addon_link": NGINX_LINK,
           "installed": None, "running": False, "state": None, "version": None, "domain": "", "domain_matches": None,
           "customize_active": None, "customize_default": "", "default_matches": None, "default_missing": None,
           "undo": fq.db.get_setting(UNDO_KEY) is not None, "error": None, "message": "",
           "proxy_trusted": proxy_trusted(fq), "proxy_net": netfilter.SUPERVISOR_NET,
           "allow": fs["snippet"]["networks"], "allow_source": fs["snippet"]["source"]}
    job = restart_job(fq) or {}
    out.update(restarting=bool(job.get("running")), restart_error=job.get("error") if not job.get("running") else None)
    try:
        async with _supervisor(s) as c:
            info = await _nginx_info(c)
    except SupervisorError as e:
        out.update(error=e.kind, message=supervisor_message(e))
        info = None
    if info is not None:
        opt = info.get("options") if isinstance(info.get("options"), dict) else {}
        cust = opt.get("customize") if isinstance(opt.get("customize"), dict) else {}
        domain = str(opt.get("domain") or "").strip().lower().rstrip(".")
        out.update(installed=True, state=info.get("state"), running=info.get("state") == "started",
                   version=info.get("version"), domain=domain, domain_matches=bool(domain) and domain == host.rstrip("."),
                   customize_active=bool(cust.get("active")), customize_default=str(cust.get("default") or ""),
                   default_matches=_default_matches(str(cust.get("default") or ""), fs["file"]),
                   default_missing=not str(cust.get("default") or "").strip())
    elif out["error"] is None:
        out["installed"] = False
    # while the NGINX app restarts there is nothing to test (the UI waits for «restarting» to end)
    out["probe"] = await probe(fq) if with_probe and url and not out["restarting"] else {"state": "none"}
    out["test"] = out["probe"].get("state")
    out["reachable"] = out["test"] in ("ok", "active")
    # «active» only with the trusted proxy too: without it Family Quest blocks everybody who comes through NGINX
    out["ready"] = out["reachable"] and out["proxy_trusted"]
    # the block is set up but no longer what Family Quest would write (the App URL or the allowed networks changed
    # since – the whole file is compared): «Update HTTPS» rewrites the file and restarts
    out["needs_update"] = bool(out["https"] and fs["file_ours"] and not fs["file_current"])
    return out


async def _wait_started(c: httpx.AsyncClient) -> str | None:
    state = None
    for _ in range(WAIT_START):
        info = await _nginx_info(c) or {}
        state = info.get("state")
        if state == "started":
            return state
        await _SLEEP(1)
    return state


async def _restart(c: httpx.AsyncClient, state: str | None) -> str | None:
    """Restart the NGINX app (start it when it is stopped) and wait until it runs (at most about WAIT_START seconds)."""
    await _sup(c, "POST", f"/addons/{NGINX_SLUG}/{'restart' if state == 'started' else 'start'}")
    return await _wait_started(c)


async def _probe_after_start(fq) -> dict:
    """NGINX needs a moment after «started»: a few tries until the address answers."""
    res = await probe(fq)
    for _ in range(3):
        if res.get("state") in ("ok", "active"):
            break
        await _SLEEP(2)
        res = await probe(fq)
    return res


def _remember(fq, undo: dict) -> None:
    """What the setup changed, for «Undo» – a second setup keeps the first «before» (before Family Quest touched it)."""
    prev = fq.db.get_setting(UNDO_KEY)
    fq.db.set_setting(UNDO_KEY, {**undo, **(prev if isinstance(prev, dict) else {})})


async def nginx_setup(fq, overwrite: bool = False, who: str = "", check_proxies=None) -> dict:
    """HTTPS through the NGINX app in one go – only after the parents confirmed (the API checks confirm):
    (a) our block into /share (a different file only with overwrite), (b) customize.active on, and customize.default
    = nginx_proxy_default*.conf when it is missing or empty – the full options, only these values changed, the values
    before kept for «Undo», (c) another customize.default is not touched (a warning when it does not include our file),
    (p) 172.30.32.0/23 into the trusted proxies when it is not covered yet – checked by `check_proxies` (the checks of
    PUT /public-access, the lock-out check included) before anything changes, (d) restart the NGINX app (start when
    stopped) – whenever something changed, or the test does not find the block yet. The restart runs in the background
    about a second after the answer (the parent area may itself come through NGINX): the answer says restarting, the
    UI then waits on GET /nginx-status (restarting, then the test).
    Raises SupervisorError / FileRefused; returns the steps with their result."""
    url = fq.db.get_setting("public_url") or ""
    if not _is_https_app(url):
        raise FileRefused(400, _t("First save an https App URL (not Nabu Casa)"))
    _busy(fq)
    s = fq.settings
    steps: dict = {}
    async with _supervisor(s, timeout=90) as c:
        info = await _nginx_info(c)
        if info is None:
            return {"ok": False, "result": "not_installed", "addon_link": NGINX_LINK, "steps": steps}
        # (p) checked first – a refusal (lock-out) changes nothing at all
        proxies = list(fq.db.get_setting("trusted_proxies") or [])
        add_proxy = not proxy_trusted(fq)
        if add_proxy:
            proxies = proxies + [netfilter.SUPERVISOR_NET]
            proxies = check_proxies(proxies) if check_proxies else netfilter.parse(proxies)
        acc = await home_access(s)
        out = nginx_snippet(fq, acc)
        # our own generated file (its first line, NGINX_MARK) from an earlier setup or version – e.g. with a narrower
        # allow list – is simply rewritten; only a file of someone else needs the overwrite question
        f = share_dir(s) / out["file"]
        mine = f.is_file() and not f.is_symlink() and (await asyncio.to_thread(_read, f) or "").startswith(NGINX_MARK)
        w = await asyncio.to_thread(write_snippet, fq, out, overwrite or mine)  # (a) – 409 before NGINX is touched
        steps["file"] = {"ok": True, "changed": w["written"], "path": w["path"]}
        if w["written"]:
            log.info("HTTPS setup (%s): wrote %s", who or "parent", w["path"])
        opt = dict(info.get("options") or {})
        cust = dict(opt.get("customize") or {})
        changed = w["written"]
        if add_proxy:                                                            # (p) – remembered at once for «Undo»
            await asyncio.to_thread(fq.db.set_setting, "trusted_proxies", proxies)
            await asyncio.to_thread(_remember, fq, {"proxy": True})
            log.info("HTTPS setup (%s): %s added to the trusted proxies", who or "parent", netfilter.SUPERVISOR_NET)
        steps["proxy"] = {"ok": True, "changed": add_proxy, "value": netfilter.SUPERVISOR_NET}
        # (b) only customize.active – and customize.default when it is missing or empty (the NGINX app's standard
        # value, the include inside the Home Assistant server block: our block is a location). servers stays.
        new_cust, undo = dict(cust), {}
        if not cust.get("active"):
            new_cust["active"] = True
            undo["active"] = bool(cust.get("active", False))
        default_missing = not str(cust.get("default") or "").strip()
        if default_missing:
            new_cust["default"] = STANDARD_DEFAULT
            undo["default"] = {"absent": "default" not in cust, "value": cust.get("default")}
        if new_cust != cust:
            await _sup(c, "POST", f"/addons/{NGINX_SLUG}/options", {"options": {**opt, "customize": new_cust}})
            log.info("HTTPS setup (%s): NGINX app customize %s → %s", who or "parent",
                     {k: cust.get(k) for k in ("active", "default") if k in undo},
                     {k: new_cust[k] for k in ("active", "default") if k in undo})
            await asyncio.to_thread(_remember, fq, undo)
            changed = True
        steps["active"] = {"ok": True, "changed": "active" in undo}
        cust = new_cust
        default = str(cust.get("default") or "")                                  # (c) another pattern: never changed
        steps["default"] = {"ok": _default_matches(default, out["file"]), "value": default, "want": STANDARD_DEFAULT,
                            "changed": default_missing}
        domain = str(opt.get("domain") or "").strip().lower().rstrip(".")
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        steps["domain"] = {"ok": bool(domain) and domain == host, "value": domain, "want": host}
        state = info.get("state")
        must = changed or state != "started"
        before = None
        if not must:
            before = await probe(fq)
            must = before.get("state") not in ("ok", "active")
    if must:                                                                     # (d): after the answer
        _schedule_restart(fq, state, who, "setup")
        steps["restart"] = {"ok": True, "changed": True, "state": state, "scheduled": True}
        ok = all(st.get("ok") for st in steps.values())
        return {"ok": ok, "result": "restarting", "restarting": True, "steps": steps}
    steps["restart"] = {"ok": True, "changed": False, "state": state}
    steps["test"] = {"ok": True, **before}
    ok = all(st.get("ok") for st in steps.values())
    return {"ok": ok, "result": "ok" if ok else "incomplete", "restarting": False, "steps": steps, "probe": before}


async def _undo_proxy(fq, prev: dict, who: str) -> bool:
    """172.30.32.0/23 out of the trusted proxies – only when the setup added it (a value of the parents stays)."""
    if not prev.get("proxy"):
        return False
    proxies = list(fq.db.get_setting("trusted_proxies") or [])
    if netfilter.SUPERVISOR_NET not in proxies:
        return False
    proxies.remove(netfilter.SUPERVISOR_NET)
    await asyncio.to_thread(fq.db.set_setting, "trusted_proxies", proxies)
    log.info("HTTPS undo (%s): %s removed from the trusted proxies", who or "parent", netfilter.SUPERVISOR_NET)
    return True


async def nginx_undo(fq, who: str = "") -> dict:
    """«Undo»: customize.active of the NGINX app back to what it was before the setup – and customize.default, when the
    setup filled it in (full options, only these values) – and 172.30.32.0/23 out of the trusted proxies, when the setup
    added it; then restart the NGINX app (in the background, after the answer – like the setup). Our file in /share
    stays (without customize it is not read)."""
    prev = fq.db.get_setting(UNDO_KEY)
    if not isinstance(prev, dict):
        raise FileRefused(400, _t("Nothing to undo"))
    _busy(fq)
    async with _supervisor(fq.settings, timeout=90) as c:
        info = await _nginx_info(c)
        if info is None:
            removed = await _undo_proxy(fq, prev, who)
            await asyncio.to_thread(fq.db.set_setting, UNDO_KEY, None)
            return {"ok": True, "result": "not_installed", "addon_link": NGINX_LINK, "proxy_removed": removed}
        opt = dict(info.get("options") or {})
        cust = dict(opt.get("customize") or {})
        new_cust = dict(cust)
        if "active" in prev:
            new_cust["active"] = bool(prev["active"])
        d = prev.get("default")
        if isinstance(d, dict) and cust.get("default") == STANDARD_DEFAULT:      # only what we set ourselves
            if d.get("absent"):
                new_cust.pop("default", None)
            else:
                new_cust["default"] = d.get("value")
        if new_cust != cust:
            await _sup(c, "POST", f"/addons/{NGINX_SLUG}/options", {"options": {**opt, "customize": new_cust}})
            log.info("HTTPS undo (%s): NGINX app customize %s → %s", who or "parent", cust, new_cust)
    removed = await _undo_proxy(fq, prev, who)
    await asyncio.to_thread(fq.db.set_setting, UNDO_KEY, None)
    _schedule_restart(fq, info.get("state"), who, "undo")
    return {"ok": True, "result": "undone", "restarting": True, "proxy_removed": removed}
