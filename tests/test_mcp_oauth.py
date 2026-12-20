"""Signing in to a remote MCP server with OAuth: discovery, registration, the authorization URL, the
pending states and the token calls, against a fake provider (no network)."""

import base64
import hashlib
import json
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from cilly import mcp_oauth as MO

SERVER = "https://mcp.example.com/v1/mcp"
REDIRECT = "http://127.0.0.1:8765/oauth/callback"
AS_META = {"issuer": "https://auth.example.com", "authorization_endpoint": "https://auth.example.com/authorize",
           "token_endpoint": "https://auth.example.com/token", "registration_endpoint": "https://auth.example.com/register",
           "code_challenge_methods_supported": ["S256"]}


class FakeProvider:
    """Answers by method and URL; anything else is a 404.  Keeps every call."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, body=None, ctype=None):
        self.calls.append((method, url, body, ctype))
        status, doc, headers = self.routes.get((method, url), (404, {"error": "not_found"}, {}))
        data = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        return status, dict({"Content-Type": "application/json"}, **headers), data

    def urls(self):
        return [u for _, u, _, _ in self.calls]


def provider(routes):
    fake = FakeProvider(routes)
    p = mock.patch.object(MO, "_request", fake)
    p.start()
    return fake, p


class DiscoveryTests(unittest.TestCase):
    def fake(self, routes):
        fake, p = provider(routes)
        self.addCleanup(p.stop)
        return fake

    def test_the_401_hint_comes_first_then_the_path_then_the_root(self):
        self.assertEqual(MO.resource_metadata_urls(SERVER, "https://mcp.example.com/meta"),
                         ["https://mcp.example.com/meta",
                          "https://mcp.example.com/.well-known/oauth-protected-resource/v1/mcp",
                          "https://mcp.example.com/.well-known/oauth-protected-resource"])
        self.assertEqual(MO.resource_metadata_urls("https://mcp.example.com/", None),
                         ["https://mcp.example.com/.well-known/oauth-protected-resource"])
        self.assertEqual(MO.server_metadata_urls("https://auth.example.com/tenant1"),
                         ["https://auth.example.com/.well-known/oauth-authorization-server/tenant1",
                          "https://auth.example.com/.well-known/openid-configuration/tenant1"])

    def test_the_resource_metadata_names_the_authorization_server(self):
        fake = self.fake({
            ("GET", SERVER): (401, {}, {"WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/prm", scope="read write"'}),
            ("GET", "https://mcp.example.com/prm"): (200, {"resource": SERVER, "authorization_servers": ["https://auth.example.com"]}, {}),
            ("GET", "https://auth.example.com/.well-known/oauth-authorization-server"): (200, AS_META, {})})
        meta = MO.discover(SERVER)
        self.assertEqual((meta["token_endpoint"], meta["registration_endpoint"], meta["scope"]),
                         (AS_META["token_endpoint"], AS_META["registration_endpoint"], "read write"))
        self.assertEqual(fake.urls(), [SERVER, "https://mcp.example.com/prm",
                                       "https://auth.example.com/.well-known/oauth-authorization-server"])

    def test_without_resource_metadata_the_servers_origin_is_asked(self):
        meta = dict(AS_META, issuer="https://mcp.example.com", authorization_endpoint="https://mcp.example.com/authorize")
        fake = self.fake({("GET", "https://mcp.example.com/.well-known/oauth-authorization-server"): (200, meta, {})})
        self.assertEqual(MO.discover(SERVER)["authorization_endpoint"], "https://mcp.example.com/authorize")
        self.assertEqual(fake.urls(), [SERVER, "https://mcp.example.com/.well-known/oauth-protected-resource/v1/mcp",
                                       "https://mcp.example.com/.well-known/oauth-protected-resource",
                                       "https://mcp.example.com/.well-known/oauth-authorization-server"])

    def test_scopes_from_the_resource_metadata(self):
        self.fake({("GET", "https://mcp.example.com/.well-known/oauth-protected-resource"):
                   (200, {"authorization_servers": ["https://auth.example.com"], "scopes_supported": ["mcp:tools", "offline_access"]}, {}),
                   ("GET", "https://auth.example.com/.well-known/oauth-authorization-server"): (200, AS_META, {})})
        self.assertEqual(MO.discover(SERVER)["scope"], "mcp:tools offline_access")

    def test_metadata_it_refuses(self):
        for bad, why in ((dict(AS_META, issuer="https://evil.example"), "another issuer"),
                         (dict(AS_META, token_endpoint="http://auth.example.com/token"), "https"),
                         (dict(AS_META, authorization_endpoint="https://user:pw@auth.example.com/a"), "https"),
                         ({k: v for k, v in AS_META.items() if k != "token_endpoint"}, "token_endpoint"),
                         (dict(AS_META, code_challenge_methods_supported=["plain"]), "S256")):
            with self.subTest(why=why), self.assertRaises(MO.OAuthError) as e:
                MO.parse_server_metadata(bad, "https://auth.example.com")
            self.assertIn(why, str(e.exception))
        with self.assertRaises(MO.OAuthError):
            MO.parse_resource_metadata({"authorization_servers": ["http://auth.example.com"]})
        with self.assertRaises(MO.OAuthError):
            MO.parse_resource_metadata({"authorization_servers": []})

    def test_only_json_objects(self):
        self.fake({("GET", "https://a.example/x"): (200, b"<html>hi</html>", {"Content-Type": "text/html"}),
                   ("GET", "https://a.example/y"): (200, b"[1]", {}),
                   ("GET", "https://a.example/z"): (200, b"{broken", {})})
        for u, why in (("x", "JSON"), ("y", "object"), ("z", "broken")):
            with self.subTest(u=u), self.assertRaises(MO.OAuthError) as e:
                MO.fetch_json("GET", "https://a.example/" + u)
            self.assertIn(why, str(e.exception))

    def test_no_sign_in_found_says_so(self):
        self.fake({})
        with self.assertRaises(MO.OAuthError) as e:
            MO.discover(SERVER)
        self.assertIn("no sign-in found for mcp.example.com", str(e.exception))


class TransportTests(unittest.TestCase):
    def test_only_https_without_a_login(self):
        for url in ("http://a.example/x", "https://u:p@a.example/x", "ftp://a.example", "https:///x", "https://a.example:99999/",
                    "https://a.example/x y", 5):
            with self.subTest(url=url), self.assertRaises(MO.OAuthError):
                MO.check_url(url)
        self.assertEqual(MO.check_url("https://a.example:8443/p?q=1"), ("a.example", 8443, "/p?q=1"))

    def test_a_private_address_is_refused(self):
        for host in ("127.0.0.1", "localhost", "10.0.0.5", "169.254.169.254"):
            with self.subTest(host=host), self.assertRaises(MO.OAuthError) as e:
                MO._request("GET", f"https://{host}/.well-known/oauth-protected-resource")
            self.assertIn("private address", str(e.exception))

    def test_the_limits(self):
        conn = mock.MagicMock()
        conn.getresponse.return_value.read.side_effect = lambda n: b"x" * n
        with mock.patch.object(MO, "_PublicHTTPS", return_value=conn) as cls:
            with self.assertRaises(MO.OAuthError) as e:
                MO._request("GET", "https://a.example/x")
        self.assertIn("64 KiB", str(e.exception))
        self.assertEqual(cls.call_args.kwargs["timeout"], 10)
        conn.getresponse.return_value.read.assert_called_with(64 * 1024 + 1)
        conn.close.assert_called()


class RegistrationTests(unittest.TestCase):
    def test_the_registration_body(self):
        self.assertEqual(MO.registration_body(REDIRECT),
                         {"redirect_uris": [REDIRECT], "client_name": "cilly", "token_endpoint_auth_method": "none",
                          "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]})

    def test_registering(self):
        fake, p = provider({("POST", AS_META["registration_endpoint"]): (201, {"client_id": "abc123", "client_secret": "shh-0123"}, {})})
        self.addCleanup(p.stop)
        self.assertEqual(MO.register(AS_META, REDIRECT), {"client_id": "abc123", "client_secret": "shh-0123"})
        method, url, body, ctype = fake.calls[0]
        self.assertEqual((method, ctype, json.loads(body)), ("POST", "application/json", MO.registration_body(REDIRECT)))

    def test_without_a_registration_endpoint_it_asks_for_a_client_id(self):
        with self.assertRaises(MO.OAuthError) as e:
            MO.register({k: v for k, v in AS_META.items() if k != "registration_endpoint"}, REDIRECT)
        self.assertIn("client ID", str(e.exception))
        self.assertIn(REDIRECT, str(e.exception))

    def test_a_provider_that_takes_a_client_metadata_document_gets_cillys(self):
        meta = {k: v for k, v in AS_META.items() if k != "registration_endpoint"}
        meta = MO.parse_server_metadata(dict(meta, client_id_metadata_document_supported=True), meta["issuer"])
        self.assertTrue(meta["client_id_metadata_document_supported"])
        self.assertEqual(MO.register(meta, REDIRECT), {"client_id": MO.CLIENT_METADATA_URL})
        self.assertNotIn("client_id_metadata_document_supported", MO.parse_server_metadata(dict(meta, client_id_metadata_document_supported="yes"), meta["issuer"]))
        # registration comes first where a provider offers both
        fake, p = provider({("POST", AS_META["registration_endpoint"]): (201, {"client_id": "abc123"}, {})})
        self.addCleanup(p.stop)
        self.assertEqual(MO.register(dict(AS_META, client_id_metadata_document_supported=True), REDIRECT), {"client_id": "abc123"})

    def test_the_document_in_the_repository_is_the_one_the_client_id_names(self):
        import json, os
        with open(os.path.join(os.path.dirname(__file__), "..", "docs", "oauth-client.json"), encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(doc["client_id"], MO.CLIENT_METADATA_URL)
        self.assertEqual(MO.CLIENT_METADATA_URL, "https://cillybox.github.io/cilly/oauth-client.json")
        self.assertEqual((doc["client_name"], doc["token_endpoint_auth_method"], doc["response_types"]), ("cilly", "none", ["code"]))
        # portless first, the RFC 8252 7.3 form for a native app (Claude Code's document does the same); the
        # standard port too, for a provider that compares ports
        self.assertEqual(doc["redirect_uris"], ["http://127.0.0.1/oauth/callback", "http://127.0.0.1:8765/oauth/callback"])
        self.assertEqual(doc["application_type"], "native")
        self.assertEqual(doc["grant_types"], ["authorization_code", "refresh_token"])

    def test_a_refused_registration(self):
        fake, p = provider({("POST", AS_META["registration_endpoint"]): (400, {"error": "invalid_redirect_uri", "client_id": "x"}, {})})
        self.addCleanup(p.stop)
        with self.assertRaises(MO.OAuthError) as e:
            MO.register(AS_META, REDIRECT)
        self.assertIn("invalid_redirect_uri", str(e.exception))


class AuthorizeTests(unittest.TestCase):
    def test_the_authorization_url(self):
        verifier, challenge = MO.pkce()
        self.assertEqual(len(verifier), 86)  # 64 random bytes
        self.assertEqual(challenge, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="))
        self.assertNotEqual(MO.pkce()[0], verifier)
        meta = dict(AS_META, authorization_endpoint="https://auth.example.com/authorize?tenant=t1")
        url = MO.authorize_url(meta, "abc123", REDIRECT, challenge, "st4te", SERVER, "read write")
        u = urlparse(url)
        self.assertEqual((u.scheme, u.netloc, u.path), ("https", "auth.example.com", "/authorize"))
        self.assertEqual(parse_qs(u.query), {"tenant": ["t1"], "response_type": ["code"], "client_id": ["abc123"],
                                             "redirect_uri": [REDIRECT], "code_challenge": [challenge],
                                             "code_challenge_method": ["S256"], "state": ["st4te"], "resource": [SERVER],
                                             "scope": ["read write"]})
        self.assertNotIn(verifier, url)
        self.assertNotIn("scope", parse_qs(urlparse(MO.authorize_url(AS_META, "c", REDIRECT, challenge, "s", SERVER, None)).query))

    def test_pending_states(self):
        now = [1000.0]
        p = MO.Pending(clock=lambda: now[0])
        s = p.add({"name": "one"})
        self.assertGreaterEqual(len(s), 43)  # 32 random bytes
        self.assertEqual(p.take(s)["name"], "one")
        self.assertIsNone(p.take(s))  # once
        self.assertIsNone(p.take(None))
        s = p.add({"name": "late"})
        now[0] += 601
        self.assertIsNone(p.take(s))  # 10 min
        states = [p.add({"name": str(i)}) for i in range(7)]
        self.assertEqual([p.take(x) is not None for x in states], [False, False, True, True, True, True, True])  # at most 5


class TokenTests(unittest.TestCase):
    PEND = {"token_endpoint": AS_META["token_endpoint"], "redirect_uri": REDIRECT, "client_id": "abc123",
            "verifier": "v" * 86, "resource": SERVER}

    def test_the_code_exchange(self):
        fake, p = provider({("POST", AS_META["token_endpoint"]): (200, {"access_token": "at-0123456789", "token_type": "Bearer",
                                                                         "refresh_token": "rt-0123456789", "expires_in": 3600}, {})})
        self.addCleanup(p.stop)
        with mock.patch.object(MO.time, "time", return_value=5000.0):
            self.assertEqual(MO.exchange(dict(self.PEND, client_secret="shh-0123"), "the-code"),
                             {"access_token": "at-0123456789", "refresh_token": "rt-0123456789", "expires_at": 8600.0})
        _, _, body, ctype = fake.calls[0]
        self.assertEqual(ctype, "application/x-www-form-urlencoded")
        self.assertEqual(parse_qs(body.decode()), {"grant_type": ["authorization_code"], "code": ["the-code"], "redirect_uri": [REDIRECT],
                                                   "client_id": ["abc123"], "client_secret": ["shh-0123"],
                                                   "code_verifier": ["v" * 86], "resource": [SERVER]})

    def test_the_refresh(self):
        fake, p = provider({("POST", AS_META["token_endpoint"]): (200, {"access_token": "at-new-0123456789"}, {})})
        self.addCleanup(p.stop)
        rec = {"token_endpoint": AS_META["token_endpoint"], "client_id": "abc123", "refresh_token": "rt-0123456789"}
        self.assertEqual(MO.refresh(rec, SERVER), {"access_token": "at-new-0123456789", "refresh_token": None, "expires_at": None})
        self.assertEqual(parse_qs(fake.calls[0][2].decode()), {"grant_type": ["refresh_token"], "refresh_token": ["rt-0123456789"],
                                                               "client_id": ["abc123"], "resource": [SERVER]})
        with self.assertRaises(MO.OAuthError):
            MO.refresh(dict(rec, refresh_token=None), SERVER)

    def test_what_it_refuses_and_never_echoes(self):
        for status, doc, why in ((400, {"error": "invalid_grant", "error_description": "secret-stuff"}, "invalid_grant"),
                                 (400, {"error": "<script>"}, "HTTP 400"),
                                 (200, {"access_token": "short"}, "no usable"),
                                 (200, {"access_token": "at-0123456789", "token_type": "mac"}, "bearer"),
                                 (200, {"access_token": "at-0123456789", "refresh_token": 5}, "refresh")):
            fake, p = provider({("POST", "https://auth.example.com/token"): (status, doc, {})})
            with self.subTest(why=why), self.assertRaises(MO.OAuthError) as e:
                MO.exchange(self.PEND, "c")
            p.stop()
            self.assertIn(why, str(e.exception))
            self.assertNotIn("secret-stuff", str(e.exception))

    def test_due(self):
        self.assertTrue(MO.due({"expires_at": 1119.0}, 1000.0))
        self.assertFalse(MO.due({"expires_at": 1121.0}, 1000.0))
        self.assertFalse(MO.due({"expires_at": None}, 1000.0))


if __name__ == "__main__":
    unittest.main()
