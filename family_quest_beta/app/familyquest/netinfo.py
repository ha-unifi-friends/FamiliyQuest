"""How devices reach the app directly (QR codes for tablets, kiosk dashboard, game guests): the direct access in the
home network (http://<HA-IP>:<port>/) or the public address the parents set (e.g. https://ha.example.org/familyquest/
behind the NGINX app of Home Assistant) – and the NGINX help for that (nginx_snippet)."""
from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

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


def _nginx_allow(networks: list[str]) -> list[str]:
    """allow lines for NGINX from the network lists (a range becomes its CIDR blocks)."""
    out = []
    for n in networks:
        try:
            if "-" in n:
                a, b = (ipaddress.ip_address(x.strip()) for x in n.split("-", 1))
                out += [str(x) for x in ipaddress.summarize_address_range(a, b)]
            else:
                out.append(str(ipaddress.ip_network(n, strict=False)))
        except (ValueError, TypeError):
            continue
    return list(dict.fromkeys(out))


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
    nets = _nginx_allow(fq.db.get_setting("allowed_networks") or []) or _nginx_allow(acc.get("networks") or []) \
        or ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"]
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
    return {"text": "\n".join(lines), "path": path, "target": target, "networks": nets, "file": file,
            "default_path": default_path}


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
