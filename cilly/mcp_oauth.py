"""Signing in to a remote MCP server with OAuth, as the MCP authorization spec asks: discovery
(RFC 9728, RFC 8414), dynamic client registration (RFC 7591), the authorization code with PKCE
(RFC 7636) and the resource indicator (RFC 8707).

You sign in in your own browser.  The panel only calls the server's address from your config and
the addresses that metadata from there names: https only, public addresses only, 10 s, 64 KiB,
JSON only.  The tokens it gets are kept like any other secret and never reach a VM.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import secrets
import socket
import ssl
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from . import egress_proxy as E
from .projects import size_text

TIMEOUT = 10
MAX_BYTES = 64 * 1024
STATE_TTL = 600
MAX_PENDING = 5
REFRESH_BEFORE = 120  # seconds before the access token runs out
TOKEN_RE = re.compile(r"[!-~]{8,4096}")  # what the egress proxy takes as a token (its TOKEN_RE)
_WORD = re.compile(r"[A-Za-z0-9_.-]{1,80}")


class OAuthError(Exception):
    pass


class _PublicHTTPS(http.client.HTTPSConnection):
    """Connects to the public address it checked, never to one on this PC or its network."""

    def connect(self):
        try:
            family, sa = E.resolve_global(self.host, self.port)
        except E.Refused:
            raise OAuthError(f"{self.host} has a private address") from None
        except OSError:
            raise OAuthError(f"can't find {self.host}") from None
        s = socket.socket(family, socket.SOCK_STREAM)
        try:
            s.settimeout(self.timeout)
            s.connect(sa)
            self.sock = self._context.wrap_socket(s, server_hostname=self.host)
        except BaseException:
            s.close()
            raise


def check_url(url) -> tuple:
    """(host, port, path with query) of an https address without a login in it."""
    u = urlparse(url) if isinstance(url, str) and len(url) <= 2000 else None
    try:
        port = u.port if u else None
    except ValueError:
        u = None
    if not u or u.scheme != "https" or not u.hostname or u.username or u.password or any(c.isspace() for c in url):
        raise OAuthError(f"not an https address: {str(url)[:200]}")
    return u.hostname, port or 443, (u.path or "/") + (f"?{u.query}" if u.query else "")


def _request(method: str, url: str, body: bytes | None = None, ctype: str | None = None) -> tuple:
    """(status, headers, body) of one call, without following redirects."""
    host, port, path = check_url(url)
    conn = _PublicHTTPS(host, port, timeout=TIMEOUT, context=ssl.create_default_context())
    headers = {"Accept": "application/json", "User-Agent": "cilly"}
    if ctype:
        headers["Content-Type"] = ctype
    try:
        conn.request(method, path, body=body, headers=headers)
        r = conn.getresponse()
        data = r.read(MAX_BYTES + 1)
    except OAuthError:
        raise
    except (OSError, http.client.HTTPException) as e:
        raise OAuthError(f"couldn't reach {host} ({e.__class__.__name__})") from None
    finally:
        conn.close()
    if len(data) > MAX_BYTES:
        raise OAuthError(f"{host} answered with more than {size_text(MAX_BYTES)}")
    return r.status, r.headers, data


def fetch_json(method: str, url: str, form: dict | None = None, doc: dict | None = None) -> tuple:
    """(status, JSON object) of one call; anything but a JSON object is refused."""
    body, ctype = None, None
    if form is not None:
        body, ctype = urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif doc is not None:
        body, ctype = json.dumps(doc).encode(), "application/json"
    status, headers, data = _request(method, url, body, ctype)
    host = check_url(url)[0]
    if (headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
        raise OAuthError(f"{host} didn't answer with JSON")
    try:
        obj = json.loads(data)
    except ValueError:
        raise OAuthError(f"{host} answered with broken JSON") from None
    if not isinstance(obj, dict):
        raise OAuthError(f"{host} didn't answer with a JSON object")
    return status, obj


def _get_json(url: str) -> dict:
    status, obj = fetch_json("GET", url)
    if status != 200:
        raise OAuthError(f"{check_url(url)[0]} answered {status}")
    return obj


def _auth_param(header: str, name: str) -> str | None:
    m = re.search(rf'(?:^|[\s,]){name}="([^"]*)"', header or "") or re.search(rf"(?:^|[\s,]){name}=([^\s,\"]+)", header or "")
    return m.group(1) if m else None


def probe(server_url: str) -> tuple:
    """The resource metadata address and scope a server names in its 401, if it does."""
    try:
        status, headers, _ = _request("GET", server_url)
    except OAuthError:
        return None, None
    if status != 401:
        return None, None
    www = headers.get("WWW-Authenticate") or ""
    return _auth_param(www, "resource_metadata"), _auth_param(www, "scope")


def resource_metadata_urls(server_url: str, hint: str | None) -> list:
    """Where to look for the protected resource metadata, in order (RFC 9728, the MCP spec)."""
    host, port, path = check_url(server_url)
    origin = "https://" + urlparse(server_url).netloc
    path = path.split("?", 1)[0].rstrip("/")
    return ([hint] if hint else []) + ([f"{origin}/.well-known/oauth-protected-resource{path}"] if path else []) \
        + [f"{origin}/.well-known/oauth-protected-resource"]


def parse_resource_metadata(obj: dict) -> dict:
    servers = obj.get("authorization_servers")
    if not isinstance(servers, list) or not servers or not isinstance(servers[0], str):
        raise OAuthError("the resource metadata names no authorization server")
    check_url(servers[0])
    scopes = obj.get("scopes_supported")
    ok = isinstance(scopes, list) and all(isinstance(s, str) and _scope_ok(s) for s in scopes)
    return {"issuer": servers[0], "scopes": " ".join(scopes) if ok and scopes else None}


def server_metadata_urls(issuer: str) -> list:
    """RFC 8414 puts the well-known part between the host and the issuer's path; OpenID Connect after it."""
    check_url(issuer)
    u = urlparse(issuer)
    path = u.path.rstrip("/")
    return [f"https://{u.netloc}/.well-known/oauth-authorization-server{path}",
            f"https://{u.netloc}/.well-known/openid-configuration{path}"]


def parse_server_metadata(obj: dict, issuer: str) -> dict:
    if not isinstance(obj.get("issuer"), str) or obj["issuer"].rstrip("/") != issuer.rstrip("/"):
        raise OAuthError("the metadata is for another issuer")  # RFC 8414 3.3
    out = {"issuer": issuer}
    for k in ("authorization_endpoint", "token_endpoint"):
        if not isinstance(obj.get(k), str):
            raise OAuthError(f"the metadata has no {k}")
        check_url(obj[k])
        out[k] = obj[k]
    if obj.get("registration_endpoint") is not None:
        check_url(obj["registration_endpoint"])
        out["registration_endpoint"] = obj["registration_endpoint"]
    if obj.get("client_id_metadata_document_supported") is True:
        out["client_id_metadata_document_supported"] = True
    methods = obj.get("code_challenge_methods_supported")
    if methods is not None and (not isinstance(methods, list) or "S256" not in methods):
        raise OAuthError("the provider doesn't support PKCE with S256")
    return out


def discover(server_url: str) -> dict:
    """The authorization server's endpoints for an MCP server, and the scopes it suggests.  Without
    resource metadata, the server's own origin is taken as the authorization server."""
    hint, scope = probe(server_url)
    prm, last = None, None
    for url in resource_metadata_urls(server_url, hint):
        try:
            prm = parse_resource_metadata(_get_json(url))
            break
        except OAuthError as e:
            last = e
    issuer = prm["issuer"] if prm else "https://" + urlparse(server_url).netloc
    for url in server_metadata_urls(issuer):
        try:
            meta = parse_server_metadata(_get_json(url), issuer)
        except OAuthError as e:
            last = e
            continue
        meta["scope"] = scope if scope and _scope_ok(scope) else prm["scopes"] if prm else None
        return meta
    raise OAuthError(f"no sign-in found for {check_url(server_url)[0]} ({last})")


# cilly's client metadata document (draft-ietf-oauth-client-id-metadata-document), docs/oauth-client.json on the
# project's GitHub Pages site: a provider that registers no clients reads it instead, as it does Claude Code's.
CLIENT_METADATA_URL = "https://cillybox.github.io/cilly/oauth-client.json"


def registration_body(redirect_uri: str) -> dict:
    return {"redirect_uris": [redirect_uri], "client_name": "cilly", "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}


def register(meta: dict, redirect_uri: str) -> dict:
    """A client of our own: dynamic client registration (RFC 7591) where the provider offers it, else cilly's
    client metadata document, whose address is the client ID."""
    if not meta.get("registration_endpoint"):
        if meta.get("client_id_metadata_document_supported"):
            return {"client_id": CLIENT_METADATA_URL}
        raise OAuthError("the provider needs a client ID. Register cilly there with the redirect address "
                         f"{redirect_uri}, and give the server its client ID")
    status, obj = fetch_json("POST", meta["registration_endpoint"], doc=registration_body(redirect_uri))
    cid, secret = obj.get("client_id"), obj.get("client_secret")
    if status not in (200, 201) or not isinstance(cid, str) or not re.fullmatch(r"[!-~]{1,512}", cid):
        raise OAuthError(f"the provider refused to register cilly ({_why(obj, status)})")
    out = {"client_id": cid}
    if isinstance(secret, str) and re.fullmatch(r"[!-~]{1,512}", secret):
        out["client_secret"] = secret
    return out


def pkce() -> tuple:
    """(verifier, S256 challenge), from 64 random bytes."""
    verifier = secrets.token_urlsafe(64)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def authorize_url(meta: dict, client_id: str, redirect_uri: str, challenge: str, state: str, resource: str,
                  scope: str | None) -> str:
    u = urlparse(meta["authorization_endpoint"])
    q = parse_qsl(u.query, keep_blank_values=True) + [
        ("response_type", "code"), ("client_id", client_id), ("redirect_uri", redirect_uri),
        ("code_challenge", challenge), ("code_challenge_method", "S256"), ("state", state), ("resource", resource)]
    if scope:
        q.append(("scope", scope))
    return urlunparse(u._replace(query=urlencode(q)))


class Pending:
    """Sign-ins started from the panel and not back yet, by their state: in memory only."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._by_state: dict = {}

    def add(self, entry: dict) -> str:
        state = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._by_state = {s: e for s, e in self._by_state.items() if e["expires"] > now}
            while len(self._by_state) >= MAX_PENDING:
                del self._by_state[min(self._by_state, key=lambda s: self._by_state[s]["expires"])]
            self._by_state[state] = dict(entry, expires=now + STATE_TTL)
        return state

    def take(self, state) -> dict | None:
        """The sign-in this state belongs to, once: gone after this, whatever happens next."""
        if not isinstance(state, str):
            return None
        with self._lock:
            e = self._by_state.pop(state, None)
            return e if e and e["expires"] > self._clock() else None


def _why(obj: dict, status: int) -> str:
    err = obj.get("error")
    return err if isinstance(err, str) and _WORD.fullmatch(err) else f"HTTP {status}"


def _scope_ok(s: str) -> bool:
    return 0 < len(s) <= 1000 and all(0x21 <= ord(c) <= 0x7e or c == " " for c in s) and '"' not in s and "\\" not in s


def token_request(endpoint: str, form: dict, now: float | None = None) -> dict:
    """POST to the token endpoint: {access_token, refresh_token or None, expires_at or None}."""
    status, obj = fetch_json("POST", endpoint, form={k: v for k, v in form.items() if v is not None})
    access, refresh, life = obj.get("access_token"), obj.get("refresh_token"), obj.get("expires_in")
    if status != 200:
        raise OAuthError(f"the provider refused it ({_why(obj, status)})")
    if not isinstance(access, str) or not TOKEN_RE.fullmatch(access):
        raise OAuthError("the provider sent no usable access token")
    if str(obj.get("token_type", "bearer")).lower() != "bearer":
        raise OAuthError("the provider sent a token that isn't a bearer token")
    if refresh is not None and (not isinstance(refresh, str) or not TOKEN_RE.fullmatch(refresh)):
        raise OAuthError("the provider sent a broken refresh token")
    ok_life = type(life) in (int, float) and 0 < life <= 10 * 365 * 86400
    return {"access_token": access, "refresh_token": refresh,
            "expires_at": (time.time() if now is None else now) + life if ok_life else None}


def exchange(pending: dict, code: str) -> dict:
    return token_request(pending["token_endpoint"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
        "client_id": pending["client_id"], "client_secret": pending.get("client_secret"),
        "code_verifier": pending["verifier"], "resource": pending["resource"]})


def refresh(rec: dict, resource: str) -> dict:
    if not rec.get("refresh_token"):
        raise OAuthError("the provider gave no refresh token")
    return token_request(rec["token_endpoint"], {
        "grant_type": "refresh_token", "refresh_token": rec["refresh_token"], "client_id": rec["client_id"],
        "client_secret": rec.get("client_secret"), "resource": resource})


def due(rec: dict, now: float) -> bool:
    return rec.get("expires_at") is not None and rec["expires_at"] - now < REFRESH_BEFORE
