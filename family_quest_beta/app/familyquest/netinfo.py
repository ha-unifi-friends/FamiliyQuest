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
    """Is direct access on, which host port is mapped to 8099 and which IP has Home Assistant (Supervisor API) – and
    the home networks of its interfaces: IPv4 (192.168.1.10/24 → 192.168.1.0/24) and the global IPv6 prefixes
    (`ipv6_networks`, link-local and ULA left out – fc00::/7 is allowed anyway), for the NGINX allow list."""
    port, ips, nets, nets6, hostname = None, [], [], [], None
    if s.ha_token:
        async with _supervisor(s, timeout=3) as c:
            try:
                info = await _sup(c, "GET", "/addons/self/info")
                port = (info.get("network") or {}).get("8099/tcp")
                h = str(info.get("hostname") or "").lower()        # the name of the app in the Home Assistant network
                hostname = h if _HOSTNAME.fullmatch(h) else None
            except (SupervisorError, AttributeError):
                pass
            try:
                net = await _sup(c, "GET", "/network/info")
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
                    for addr in ((itf.get("ipv6") or {}).get("address") or []):
                        if (n6 := _ipv6_prefix(addr)) and n6 not in nets6:
                            (nets6.insert(0, n6) if itf.get("primary") else nets6.append(n6))
            except (SupervisorError, AttributeError, TypeError):
                pass
    from .settings import default_port
    return {"enabled": s.direct_access, "port": port, "default_port": default_port(), "ips": ips, "networks": nets,
            "ipv6_networks": nets6, "hostname": hostname}


_ULA = ipaddress.ip_network("fc00::/7")


def _ipv6_prefix(addr) -> str | None:
    """The home network of a global IPv6 address of Home Assistant (2a02:…:5/64 → 2a02:…::/64) – None for link-local
    (fe80::), ULA (already in fc00::/7), loopback and addresses without a prefix. A longer prefix (a DHCPv6 /128) is
    widened to /64, the size of an IPv6 home network – otherwise only Home Assistant itself would be let in."""
    a = str(addr or "").strip()
    if "/" not in a:
        return None
    try:
        itf = ipaddress.ip_interface(a)
    except ValueError:
        return None
    if itf.version != 6 or itf.ip.is_link_local or itf.ip in _ULA or itf.ip.is_loopback or itf.ip.is_multicast \
            or itf.ip.is_unspecified or itf.network.prefixlen == 0:
        return None
    net = itf.network if itf.network.prefixlen <= 64 else itf.network.supernet(new_prefix=64)
    return str(net)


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
# narrow – fc00::/7 for the IPv6 ULA addresses (fd…) of the devices and the global IPv6 prefixes of Home Assistant's
# own networks (phones mostly use those). Never the internet – and never the Home Assistant network itself
# (HASSIO_NETS, denied before every allow line: 172.16.0.0/12 covers it, and a tunnel app forwarding to NGINX would
# let the internet in through it).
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


def _covered(net: str, nets: list[str]) -> bool:
    n = ipaddress.ip_network(net)
    return any(n.version == m.version and n.subnet_of(m) for m in map(ipaddress.ip_network, nets))


def nginx_allow(fq, acc: dict | None = None) -> tuple[list[str], str]:
    """Who the NGINX block lets in, and from where: the app's own allowed networks exactly («allowed»), else every
    private network and the global IPv6 prefixes of Home Assistant (`acc` – home_access) («private»). The guest
    networks always come too (Family Quest's network filter still limits guests to the guest page and the games)."""
    own = _nginx_allow(fq.db.get_setting("allowed_networks") or [])
    guests = _nginx_allow(fq.db.get_setting("guest_networks") or [])
    if own:
        return list(dict.fromkeys(own + guests)), "allowed"
    base = list(PRIVATE_NETS) + [n for n in _nginx_allow((acc or {}).get("ipv6_networks") or []) if ":" in n]
    return list(dict.fromkeys(base + [g for g in guests if not _covered(g, base)])), "private"


def nginx_snippet(fq, acc: dict) -> dict:
    """The location block for the NGINX app of Home Assistant (customize: /share/nginx_proxy_default_familyquest.conf,
    beta and dev their own file – nginx_names): the path of the public address, the app by its host name in the Home Assistant network (internal port 8099), the
    forwarded headers Family Quest reads from trusted proxies, WebSockets – and deny for the Home Assistant network,
    allow for the home network only (whoever reaches the app is then only stopped by the PIN of the profiles)."""
    file, default_path = nginx_names(fq.settings)
    url = fq.db.get_setting("public_url") or ""
    path = urlsplit(url).path if url else ""
    if not path or path == "/":
        path = default_path
    prefix = path.rstrip("/")
    target = f"{acc['hostname']}:{INTERNAL_PORT}" if acc.get("hostname") else (
        f"{acc['ips'][0]}:{acc.get('port') or INTERNAL_PORT}" if acc.get("ips") else f"127.0.0.1:{INTERNAL_PORT}")
    nets, source = nginx_allow(fq, acc)
    lines = ["# Family Quest behind the NGINX app of Home Assistant – made by Family Quest",
             "# (parent area › Settings › Link for tablets and phones). Only the home network may come in:",
             "# Family Quest is then only protected by the PIN of the profiles.",
             f"location = {prefix} {{",
             f"    return 301 {path};",
             "}",
             f"location {path} {{",
             *[f"    deny {n};" for n in HASSIO_NETS],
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
    async with _supervisor(s, timeout=3) as c:
        try:
            info = await _sup(c, "GET", "/addons/self/info")
            core = await _sup(c, "GET", "/core/info")
        except SupervisorError:
            return {}
    if info.get("slug"):
        _PANEL.update(slug=info["slug"], port=int(core.get("port") or 8123), ssl=bool(core.get("ssl")))
    return dict(_PANEL)


async def update_info(s) -> dict:
    """Installed and newest known version of this add-on (Supervisor store) – not cached, the store may have refreshed."""
    if not s.ha_token:
        return {}
    async with _supervisor(s, timeout=5) as c:
        try:
            info = await _sup(c, "GET", "/addons/self/info")
        except SupervisorError:
            return {}
    return {"version": info.get("version"), "latest": info.get("version_latest"),
            "update": bool(info.get("update_available"))}


# ---------------------------------------------------------------- the Supervisor API: only an allow-list of paths
# config.yaml has hassio_role: manager – the Supervisor would let the app read and change every app (options included,
# with their passwords), start, stop and restart them. Family Quest needs that only for the NGINX app, so every call
# to the Supervisor goes through _sup / _supervisor and this list: anything else raises SupervisorPathRefused before a
# request is sent – never the options of another app.
NGINX_SLUG = "core_nginx_proxy"
SUPERVISOR_PATHS = frozenset({
    ("GET", "/addons/self/info"),                        # this app: its port, host name, slug, version
    ("GET", "/network/info"),                            # Home Assistant's addresses and home networks
    ("GET", "/core/info"),                               # Home Assistant's port and https (the panel link)
    ("GET", f"/addons/{NGINX_SLUG}/info"),               # the NGINX app: installed, state, options, its address
    ("POST", f"/addons/{NGINX_SLUG}/options"),           # only customize.active / customize.default (nginx_setup / undo)
    ("POST", f"/addons/{NGINX_SLUG}/restart"),
    ("POST", f"/addons/{NGINX_SLUG}/start"),             # only by the setup, never by undo
})


class SupervisorPathRefused(RuntimeError):
    """A Supervisor call outside SUPERVISOR_PATHS – a bug, never sent."""


def _check_path(method: str, path: str) -> None:
    if (str(method).upper(), path) not in SUPERVISOR_PATHS:
        raise SupervisorPathRefused(f"{method} {path} is not allowed")


async def _guard(request: httpx.Request) -> None:
    """Event hook of every Supervisor client: the last check right before a request leaves (no query either)."""
    if request.url.query:
        raise SupervisorPathRefused(f"{request.method} {request.url.path}?… is not allowed")
    _check_path(request.method, request.url.path)


# ---------------------------------------------------------------- the NGINX app: status, automatic setup, undo
# Only through the Supervisor API, only the NGINX app (core_nginx_proxy) and only its option customize.active – never
# domain, certificate, key, Cloudflare or HSTS, never another app. Reading works with the normal role of the app,
# changing needs hassio_role: manager (config.yaml) – without it the Supervisor answers 403.
log = logging.getLogger("familyquest.netinfo")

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
# the Home Assistant (hassio) Docker networks: HA Core / host-network apps (172.30.32.1), the Supervisor (…32.2) and
# every app container – never let in by the NGINX block (a tunnel app forwarding to NGINX would come from there)
HASSIO_NETS = [netfilter.SUPERVISOR_NET, "fd0c:ac1e:2100::/48"]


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
                             headers={"Authorization": f"Bearer {s.ha_token}"}, transport=_TRANSPORT, trust_env=False,
                             event_hooks={"request": [_guard]})


async def _sup(c: httpx.AsyncClient, method: str, path: str, body: dict | None = None) -> dict:
    """The one way to the Supervisor: only SUPERVISOR_PATHS (SupervisorPathRefused otherwise, nothing sent)."""
    _check_path(method, path)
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


# ---------------------------------------------------------------- the trusted proxy «NGINX app»
# Setup trusts only the NGINX app – not the whole Home Assistant network (172.30.32.0/23: Home Assistant Core and
# host-network apps come from 172.30.32.1, every other app from its own address – each could claim any address in
# X-Forwarded-For). The setting trusted_proxies holds the entry NGINX_PROXY; its addresses are looked up at runtime
# (Supervisor: the NGINX app's ip_address, else DNS of core-nginx-proxy) and kept NGINX_TTL seconds – the address can
# change after a restart of the NGINX app or of Home Assistant, so it is never frozen in the setting.
NGINX_PROXY = NGINX_HOST
NGINX_TTL = 60.0
_NGINX_IPS: dict = {"ips": [], "at": None, "busy": False, "loop": None}
_MONO = None                                             # tests: a clock


def _now() -> float:
    import time
    return (_MONO or time.monotonic)()


def _usable_nginx_ip(v) -> str | None:
    """An address of the NGINX app: inside the Home Assistant network, never Home Assistant Core / host-network apps
    (172.30.32.1), the Supervisor (ingress, 172.30.32.2) or 0.0.0.0 (a stopped app)."""
    try:
        ip = ipaddress.ip_address(str(v or "").strip())
    except ValueError:
        return None
    if not any(ip.version == n.version and ip in n for n in map(ipaddress.ip_network, HASSIO_NETS)):
        return None
    if str(ip) in _HASSIO_FIXED:
        return None
    return str(ip)


_HASSIO_FIXED = {"172.30.32.1", "172.30.32.2", "fd0c:ac1e:2100::1", "fd0c:ac1e:2100::2"}   # HA Core / host, Supervisor


async def _dns(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        res = await asyncio.wait_for(loop.getaddrinfo(host, None), 2)
    except (OSError, asyncio.TimeoutError, UnicodeError):
        return []
    return [r[4][0] for r in res]


def _learn_nginx_ip(info: dict | None) -> None:
    """The address in an info of the NGINX app (any call that read it) – into the cache right away."""
    ip = _usable_nginx_ip((info or {}).get("ip_address"))
    if ip:
        _NGINX_IPS.update(ips=[ip], at=_now())


async def refresh_nginx_ips(s, force: bool = False) -> list[str]:
    """The addresses of the NGINX app, looked up again when older than NGINX_TTL (or force). On a failure the last
    known addresses stay (better than blocking everybody behind NGINX until it answers again)."""
    at = _NGINX_IPS["at"]
    if not force and at is not None and _now() - at < NGINX_TTL:
        return list(_NGINX_IPS["ips"])
    _NGINX_IPS["busy"] = True
    try:
        ips: list[str] = []
        if s.ha_token:
            try:
                async with _supervisor(s, timeout=3) as c:
                    ip = _usable_nginx_ip((await _sup(c, "GET", f"/addons/{NGINX_SLUG}/info")).get("ip_address"))
                ips = [ip] if ip else []
            except SupervisorError:
                pass
        if not ips:
            ips = list(dict.fromkeys(x for x in map(_usable_nginx_ip, await _DNS(NGINX_HOST)) if x))
        if ips:
            if ips != _NGINX_IPS["ips"]:
                log.info("NGINX app (trusted proxy) at %s", ", ".join(ips))
            _NGINX_IPS.update(ips=ips, at=_now())
        else:
            _NGINX_IPS["at"] = _now()                     # try again in NGINX_TTL – not on every request
        return list(_NGINX_IPS["ips"])
    finally:
        _NGINX_IPS["busy"] = False


_DNS = _dns                                              # tests: no real DNS


def remember_loop() -> None:
    """The app's event loop – a stale cache noticed in a worker thread is refreshed there."""
    try:
        _NGINX_IPS["loop"] = asyncio.get_running_loop()
    except RuntimeError:
        pass


def _kick(s) -> None:
    """The cache is stale: refresh it in the background (the request does not wait – it uses the last addresses)."""
    if _NGINX_IPS["busy"]:
        return
    _NGINX_IPS["busy"] = True

    def start():
        t = asyncio.get_running_loop().create_task(refresh_nginx_ips(s))
        _TASKS.add(t)
        t.add_done_callback(_TASKS.discard)
    try:
        asyncio.get_running_loop()
        start()
        return
    except RuntimeError:
        pass
    loop = _NGINX_IPS["loop"]
    if loop is not None and not loop.is_closed() and loop.is_running():
        loop.call_soon_threadsafe(start)
    else:
        _NGINX_IPS["busy"] = False


def nginx_proxy_ips(s=None) -> list[str]:
    """The cached addresses of the NGINX app (sync – for every request); a stale cache is refreshed in the background."""
    at = _NGINX_IPS["at"]
    if s is not None and (at is None or _now() - at >= NGINX_TTL):
        _kick(s)
    return list(_NGINX_IPS["ips"])


def is_nginx_entry(v) -> bool:
    return str(v or "").strip().lower() == NGINX_PROXY


def has_nginx_entry(proxies) -> bool:
    return any(is_nginx_entry(x) for x in proxies or [])


def expand_proxies(s, proxies) -> list[str]:
    """The trusted proxies as networks: the entry NGINX_PROXY becomes the NGINX app's current addresses (/32)."""
    out = []
    for n in proxies or []:
        if is_nginx_entry(n):
            out += [f"{ip}/{32 if ':' not in ip else 128}" for ip in nginx_proxy_ips(s)]
        else:
            out.append(str(n))
    return list(dict.fromkeys(out))


def clean_proxies(values) -> list[str]:
    """netfilter.parse for the trusted proxies – plus the entry «NGINX app» (NGINX_PROXY), kept in its place."""
    out = []
    for v in values or []:
        if is_nginx_entry(v):
            out.append(NGINX_PROXY)
        else:
            out += netfilter.parse([v])
    return list(dict.fromkeys(out))


def proxy_label(ips: list[str] | None = None) -> str:
    """«NGINX app (172.30.33.4)» – how the entry is shown."""
    ips = nginx_proxy_ips() if ips is None else ips
    return _t("NGINX app") + (f" ({', '.join(ips)})" if ips else "")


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
    _learn_nginx_ip(info)
    return info


def _is_https_app(url: str) -> bool:
    p = urlsplit(url or "")
    return p.scheme == "https" and bool(p.hostname) and not re.search(r"(^|\.)nabu\.casa\.?$", p.hostname or "", re.I)


def classify_probe(status: int | None, body: bytes | str | None, ctype: str = "", version: str | None = None) -> dict:
    """What an answer of <App URL>api/info tells: ok (Family Quest answers – this one), active (NGINX handles the path
    and refuses this address: its allow/deny – the app is not in the home network), refused_by_app (NGINX passed it on
    but Family Quest itself refused – its own 403 JSON with a detail: direct access off, the network filter),
    not_active (Home Assistant, 404, another page: the block is not in use), unreachable (no answer at all)."""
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
        if "json" in (ctype or "").lower():
            try:
                d = json.loads(body or b"")
            except ValueError:
                d = None
            if isinstance(d, dict) and isinstance(d.get("detail"), str) and d["detail"].strip():
                return {"state": "refused_by_app", "status": 403, "detail": d["detail"].strip()[:300]}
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
    """Does Family Quest trust the NGINX app – the entry «NGINX app» (with a known address), or an own entry of the
    parents that covers its address (e.g. 172.30.32.0/23 typed by hand)? Without it Family Quest only sees the NGINX
    app's own address – the network filter then blocks everybody behind it."""
    proxies = list(fq.db.get_setting("trusted_proxies") or [])
    ips = nginx_proxy_ips(fq.settings)
    if has_nginx_entry(proxies):
        return bool(ips)
    manual = [str(n) for n in proxies if not is_nginx_entry(n)]
    if not manual:
        return False
    if ips:
        return all(netfilter.allowed(ip, manual) for ip in ips)
    want = ipaddress.ip_network(netfilter.SUPERVISOR_NET)          # address unknown: only the whole network is sure
    for n in manual:
        try:
            if "-" in n:
                lo, hi = (ipaddress.ip_address(x.strip()) for x in n.split("-", 1))
                if lo.version == 4 and lo <= want[0] and want[-1] <= hi:
                    return True
            elif want.subnet_of(ipaddress.ip_network(n, strict=False)):
                return True
        except (ValueError, TypeError):
            continue
    return False


def migrate_proxy(fq) -> bool:
    """1.2.2 betas trusted the whole Home Assistant network (172.30.32.0/23) – the entry the setup added (recorded in
    nginx_undo) becomes «NGINX app» once its address is known. An entry the parents typed themselves stays."""
    prev = fq.db.get_setting(UNDO_KEY)
    proxies = list(fq.db.get_setting("trusted_proxies") or [])
    if not (isinstance(prev, dict) and prev.get("proxy")) or netfilter.SUPERVISOR_NET not in proxies or not nginx_proxy_ips():
        return False
    new = list(dict.fromkeys(NGINX_PROXY if n == netfilter.SUPERVISOR_NET else n for n in proxies))
    fq.db.set_setting("trusted_proxies", new)
    log.info("Trusted proxies: %s (the whole Home Assistant network) replaced by the NGINX app (%s)",
             netfilter.SUPERVISOR_NET, ", ".join(nginx_proxy_ips()))
    return True


def direct_off(s) -> bool:
    """Inside Home Assistant without the option direct_access only ingress may talk to Family Quest (main.access) – the
    NGINX app then always gets Family Quest's 403."""
    return bool(getattr(s, "ha_enabled", False)) and not getattr(s, "direct_access", False)


def direct_off_message() -> str:
    return _t("Direct access must be on – the NGINX app reaches Family Quest through it. In Home Assistant open the app › Configuration, switch on direct_access and restart the app.")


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
        await refresh_nginx_ips(fq.settings, force=True)     # its address may be another one after the restart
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
    job = restart_job(fq) or {}
    out = {"public_url": url, "host": host, "https": _is_https_app(url), "nabu": bool(re.search(r"(^|\.)nabu\.casa\.?$", host)),
           "file": fs["file"], "share": fs["share"], "file_exists": fs["file_exists"], "file_current": fs["file_current"],
           "file_ours": fs["file_ours"], "path": fs["snippet"]["path"], "addon_link": NGINX_LINK,
           "installed": None, "running": False, "state": None, "version": None, "domain": "", "domain_matches": None,
           "customize_active": None, "customize_default": "", "default_matches": None, "default_missing": None,
           "undo": fq.db.get_setting(UNDO_KEY) is not None, "error": None, "message": "",
           "allow": fs["snippet"]["networks"], "allow_source": fs["snippet"]["source"],
           "direct_off": direct_off(s), "direct_message": direct_off_message() if direct_off(s) else ""}
    out.update(restarting=bool(job.get("running")), restart_error=job.get("error") if not job.get("running") else None)
    try:
        async with _supervisor(s) as c:
            info = await _nginx_info(c)
    except SupervisorError as e:
        out.update(error=e.kind, message=supervisor_message(e))
        info = None
    await refresh_nginx_ips(s)
    if await asyncio.to_thread(migrate_proxy, fq):
        out["undo"] = True
    ips = nginx_proxy_ips()
    out.update(proxy_trusted=proxy_trusted(fq), proxy_entry=NGINX_PROXY, proxy_ips=ips, proxy_label=proxy_label(ips),
               proxy_nginx=has_nginx_entry(fq.db.get_setting("trusted_proxies") or []))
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
    # «active» only with the trusted proxy too: without it Family Quest blocks everybody who comes through NGINX – and
    # never without direct access (Family Quest refuses the NGINX app then)
    out["ready"] = out["reachable"] and out["proxy_trusted"] and not out["direct_off"]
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
        if res.get("state") in ("ok", "active", "refused_by_app"):
            break
        await _SLEEP(2)
        res = await probe(fq)
    return res


def _remember(fq, undo: dict) -> None:
    """What the setup changed, for «Undo» – a second setup keeps the first «before» (before Family Quest touched it)."""
    prev = fq.db.get_setting(UNDO_KEY)
    fq.db.set_setting(UNDO_KEY, {**undo, **(prev if isinstance(prev, dict) else {})})


async def nginx_setup(fq, overwrite: bool = False, who: str = "", check_proxies=None) -> dict:
    """HTTPS through the NGINX app in one go – only after the parents confirmed (the API checks confirm) and only with
    direct access on (the NGINX app reaches Family Quest through it):
    (a) our block into /share (a different file only with overwrite), (b) customize.active on, and customize.default
    = nginx_proxy_default*.conf when it is missing or empty – the full options, only these values changed, the values
    before kept for «Undo», (c) another customize.default is not touched (a warning when it does not include our file),
    (p) the entry «NGINX app» (NGINX_PROXY: only the NGINX app's own address, looked up at runtime) into the trusted
    proxies when the NGINX app is not trusted yet – checked by `check_proxies` (the checks of PUT /public-access, the
    lock-out check included) before anything changes, (d) restart the NGINX app (start when stopped) – whenever
    something changed, or the test does not find the block yet. The restart runs in the background about a second
    after the answer (the parent area may itself come through NGINX): the answer says restarting, the UI then waits on
    GET /nginx-status (restarting, then the test).
    Raises SupervisorError / FileRefused; returns the steps with their result."""
    url = fq.db.get_setting("public_url") or ""
    if not _is_https_app(url):
        raise FileRefused(400, _t("First save an https App URL (not Nabu Casa)"))
    s = fq.settings
    if direct_off(s):
        raise FileRefused(400, direct_off_message())
    _busy(fq)
    steps: dict = {}
    async with _supervisor(s, timeout=90) as c:
        info = await _nginx_info(c)                         # also learns the NGINX app's address (trusted proxy)
        if info is None:
            return {"ok": False, "result": "not_installed", "addon_link": NGINX_LINK, "steps": steps}
        await refresh_nginx_ips(s)
        await asyncio.to_thread(migrate_proxy, fq)          # an old 172.30.32.0/23 of an earlier setup → «NGINX app»
        # (p) checked first – a refusal (lock-out) changes nothing at all
        proxies = list(fq.db.get_setting("trusted_proxies") or [])
        add_proxy = not has_nginx_entry(proxies) and not proxy_trusted(fq)
        if add_proxy:
            proxies = proxies + [NGINX_PROXY]
            proxies = check_proxies(proxies) if check_proxies else clean_proxies(proxies)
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
            await asyncio.to_thread(_remember, fq, {"file": True})      # «Undo» takes it out again
        opt = dict(info.get("options") or {})
        cust = dict(opt.get("customize") or {})
        changed = w["written"]
        if add_proxy:                                                            # (p) – remembered at once for «Undo»
            await asyncio.to_thread(fq.db.set_setting, "trusted_proxies", proxies)
            await asyncio.to_thread(_remember, fq, {"proxy": True})
            log.info("HTTPS setup (%s): the NGINX app (%s) added to the trusted proxies", who or "parent",
                     ", ".join(nginx_proxy_ips()) or "?")
        steps["proxy"] = {"ok": True, "changed": add_proxy, "value": NGINX_PROXY, "label": proxy_label()}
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
            must = before.get("state") not in ("ok", "active", "refused_by_app")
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
    """The entry «NGINX app» (or the 172.30.32.0/23 of an older setup) out of the trusted proxies – only when the setup
    added it (a value of the parents stays)."""
    if not prev.get("proxy"):
        return False
    proxies = list(fq.db.get_setting("trusted_proxies") or [])
    keep = [n for n in proxies if not is_nginx_entry(n) and n != netfilter.SUPERVISOR_NET]
    if keep == proxies:
        return False
    await asyncio.to_thread(fq.db.set_setting, "trusted_proxies", keep)
    log.info("HTTPS undo (%s): the NGINX app removed from the trusted proxies", who or "parent")
    return True


def _remove_our_file(fq) -> bool:
    """Our block out of /share – only our own file (its first line NGINX_MARK), never a symlink or a file of someone
    else. True when it was removed."""
    f = share_dir(fq.settings) / nginx_names(fq.settings)[0]
    if f.is_symlink() or not f.is_file() or not (_read(f) or "").startswith(NGINX_MARK):
        return False
    try:
        f.unlink()
    except OSError:
        return False
    return True


def _our_file_there(fq) -> bool:
    f = share_dir(fq.settings) / nginx_names(fq.settings)[0]
    return f.is_file() and (_read(f) or "").startswith(NGINX_MARK)


async def nginx_undo(fq, who: str = "") -> dict:
    """«Undo»: customize.active of the NGINX app back to what it was before the setup – and customize.default, when the
    setup filled it in (full options, only these values) – and our block out of /share (customize may have been on
    before the setup: then NGINX reads the file as long as it is there). The entry «NGINX app» leaves the trusted
    proxies when the setup added it – unless our block stays active (the file could not be removed). The NGINX app is
    restarted only when it runs and something it reads changed (in the background, after the answer – like the
    setup); a stopped NGINX app is never started."""
    prev = fq.db.get_setting(UNDO_KEY)
    if not isinstance(prev, dict):
        raise FileRefused(400, _t("Nothing to undo"))
    _busy(fq)
    async with _supervisor(fq.settings, timeout=90) as c:
        info = await _nginx_info(c)
        if info is None:
            file_removed = await asyncio.to_thread(_remove_our_file, fq)
            removed = await _undo_proxy(fq, prev, who)
            await asyncio.to_thread(fq.db.set_setting, UNDO_KEY, None)
            return {"ok": True, "result": "not_installed", "addon_link": NGINX_LINK, "proxy_removed": removed,
                    "file_removed": file_removed, "restarting": False}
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
        changed = new_cust != cust
        if changed:
            await _sup(c, "POST", f"/addons/{NGINX_SLUG}/options", {"options": {**opt, "customize": new_cust}})
            log.info("HTTPS undo (%s): NGINX app customize %s → %s", who or "parent", cust, new_cust)
    file_removed = await asyncio.to_thread(_remove_our_file, fq)
    if file_removed:
        log.info("HTTPS undo (%s): our block removed from /share", who or "parent")
    active = bool(new_cust.get("active"))
    # our block still read by NGINX (customize stays on, the file could not be removed): it still passes the requests
    # on – the trusted proxy stays, or Family Quest would block everybody behind it
    block_stays = active and await asyncio.to_thread(_our_file_there, fq)
    removed = False if block_stays else await _undo_proxy(fq, prev, who)
    await asyncio.to_thread(fq.db.set_setting, UNDO_KEY, {"proxy": True} if block_stays and prev.get("proxy") else None)
    state = info.get("state")
    restart = state == "started" and (changed or (file_removed and active))
    if restart:
        _schedule_restart(fq, state, who, "undo")
    return {"ok": True, "result": "undone", "restarting": restart, "proxy_removed": removed,
            "file_removed": file_removed, "block_active": block_stays, "state": state}
