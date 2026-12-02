"""Log of logins: failed ones are shown in the parent area with IP, MAC and device name.

IP (client_ip – the one place that tells who the client is, also for the network filter and the guest networks):
through Home Assistant ingress every request comes from the Supervisor proxy (172.30.32.2); Home Assistant passes the
real address in X-Forwarded-For. Behind a reverse proxy the parents entered as trusted (Settings › Link for tablets,
e.g. the entry «NGINX app»: only the NGINX app's own address, looked up at runtime – netinfo.expand_proxies) the same.
From every other client these headers are ignored – anybody could send them – and the connection's address is used.
Device: the UniFi integration has a device_tracker per client with the attributes ip, mac, host_name – the
app mirrors the Home Assistant states (planer host), so the device is looked up there.
Successful logins are logged too: they tell who normally logs in from an address.
"""
from __future__ import annotations

import ipaddress

from .api.auth import INGRESS_IP
from . import netfilter

KEEP_DAYS = 180
SUPERVISOR_INTERNAL = ("172.30.32.", "172.30.33.")     # the proxies of Home Assistant itself (hassio network)
_SCOPE_KEY = "fq.client_ip"


def trusted_proxies(request) -> list[str]:
    """The reverse proxies the parents trust (setting trusted_proxies) as networks – the entry «NGINX app» becomes the
    NGINX app's current address(es); [] without an app (tests with a fake request)."""
    fq = getattr(getattr(getattr(request, "app", None), "state", None), "fq", None)
    if fq is None:
        return []
    try:
        from .netinfo import expand_proxies
        return expand_proxies(fq.settings, fq.db.get_setting("trusted_proxies") or [])
    except Exception:  # noqa: BLE001 – never fail a request because of the setting
        return []


def from_trusted_proxy(request, proxies: list[str] | None = None) -> bool:
    """The connection comes from Home Assistant ingress or from a reverse proxy the parents trust."""
    host = request.client.host if getattr(request, "client", None) else ""
    if host == INGRESS_IP:
        return True
    proxies = trusted_proxies(request) if proxies is None else proxies
    return bool(proxies) and netfilter.allowed(host, proxies)


def _ip(v: str) -> str | None:
    v = v.strip().strip('"')
    if v.startswith("[") and "]" in v:                      # [2001:db8::1]:1234
        v = v[1:v.index("]")]
    try:
        return str(ipaddress.ip_address(v))
    except ValueError:
        return None


def forwarded_ip(host: str, headers, proxies: list[str]) -> str:
    """The client behind trusted proxies: X-Forwarded-For (else X-Real-IP), read from the right – every proxy appends
    the address it saw, so the right-most address that is not one of the trusted proxies is the client; what stands
    further left could have been sent by the client itself. The addresses of Home Assistant's own network
    (SUPERVISOR_INTERNAL) are skipped only through ingress (`host` is the Supervisor proxy) – behind any other proxy
    an address in 172.30.32.x/33.x is an app of Home Assistant that is not trusted, and so the client."""
    ingress = host == INGRESS_IP
    parts = [x.strip() for x in (headers.get("x-forwarded-for") or "").split(",") if x.strip()]
    if not parts and (real := (headers.get("x-real-ip") or "").strip()):
        parts = [real]
    for raw in reversed(parts):
        ip = _ip(raw)
        if ip is None:                                      # not an address: a proxy never writes that – stop here
            return host
        if (ingress and ip.startswith(SUPERVISOR_INTERNAL)) or (proxies and netfilter.allowed(ip, proxies)):
            continue
        return ip
    if parts:                                               # only proxies: the left-most is the first one
        return _ip(parts[0]) or host
    return host


def client_ip(request) -> str:
    """The address of the client (see the top of this file) – worked out once per request."""
    scope = getattr(request, "scope", None)
    if isinstance(scope, dict) and _SCOPE_KEY in scope:
        return scope[_SCOPE_KEY]
    host = request.client.host if getattr(request, "client", None) else ""
    proxies = trusted_proxies(request)
    ip = forwarded_ip(host, request.headers, proxies) if from_trusted_proxy(request, proxies) else host
    if isinstance(scope, dict):
        scope[_SCOPE_KEY] = ip
    return ip


def device(fq, ip: str) -> tuple[str | None, str | None]:
    """(device name, MAC) of the address from the UniFi device trackers in Home Assistant."""
    host = getattr(fq, "planer_host", None)
    if not ip or host is None:
        return None, None
    best = None
    for st in host.hass.states.async_all("device_tracker"):
        a = st.attributes or {}
        if str(a.get("ip") or a.get("ip_address") or "") != ip:
            continue
        cand = (a.get("friendly_name") or a.get("host_name") or a.get("hostname") or st.entity_id,
                a.get("mac") or a.get("mac_address"))
        if st.state == "home" or best is None:          # an online tracker wins over an old one with the same IP
            best = cand
    return best or (None, None)


def record(fq, request, kind: str, profile_id: int | None, ok: bool) -> None:
    ip = client_ip(request)
    name, mac = device(fq, ip)
    fq.db.x("INSERT INTO login_log(kind, profile_id, ok, ip, device, mac) VALUES(?,?,?,?,?,?)",
            kind, profile_id, int(bool(ok)), ip or None, name, mac)
    from .privacy import login_cap_days                 # kept longer when the parents keep the login log longer (Privacy)
    keep = login_cap_days(fq.db, KEEP_DAYS)
    if keep is not None:
        fq.db.x("DELETE FROM login_log WHERE at < datetime('now','localtime',?)", f"-{keep} days")


def failures(fq, days: int = 30, limit: int = 100) -> list[dict]:
    """Failed logins, newest first, with the profile that normally logs in successfully from that address."""
    rows = fq.db.q(
        """SELECT l.*, p.name AS profile_name FROM login_log l LEFT JOIN profile p ON p.id = l.profile_id
           WHERE l.ok = 0 AND l.at >= datetime('now','localtime',?) ORDER BY l.id DESC LIMIT ?""", f"-{days} days", limit)
    usual: dict[str, dict | None] = {}
    for r in rows:
        ip = r["ip"] or ""
        if ip not in usual:
            u = fq.db.q1(
                """SELECT p.name, COUNT(*) AS n, MAX(l.at) AS last FROM login_log l JOIN profile p ON p.id = l.profile_id
                   WHERE l.ok = 1 AND l.ip = ? GROUP BY l.profile_id ORDER BY n DESC, last DESC LIMIT 1""", ip) if ip else None
            usual[ip] = u
        r["usual"] = usual[ip]
    return rows
