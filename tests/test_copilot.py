"""Copilot search (app/copilot.py + /api/copilot + delegated tokens in app/auth.py). No network."""
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

import authkit
from app import ai, copilot, create_app
from app.auth import AuthConfig, AuthConfigError
from app.storage.fake import FakeStorage

SITE = "https://contoso.sharepoint.com/sites/Practice/"


def hit(url, text="Robert's HC POA alternate is still missing.", title=None, label=None):
    h = {"webUrl": url, "extracts": [{"text": text, "relevanceScore": 0.9}], "resourceType": "listItem"}
    if title:
        h["resourceMetadata"] = {"title": title}
    if label:
        h["sensitivityLabel"] = {"displayName": label}
    return h


class FakeRetrieval:
    def __init__(self, hits=None, status=200):
        self.hits, self.status, self.calls = hits or [], status, []

    def __call__(self, url, json=None, headers=None):
        self.calls.append((url, json, headers))
        return SimpleNamespace(status_code=self.status, json=lambda: {"retrievalHits": self.hits})


# ---- scope guards -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    None, "", "https://contoso.sharepoint.com/sites/Practice",  # no trailing slash
    'https://contoso.sharepoint.com/sites/Q" OR path:"https://contoso.sharepoint.com/',  # KQL injection
    "https://contoso.sharepoint.com/", "https://evil.example/sites/X/", "http://contoso.sharepoint.com/sites/X/",
    "https://contoso.sharepoint.com/sites/X/Shared Documents/",
])
def test_scope_filter_only_from_a_clean_site_url(url):
    with pytest.raises(copilot.CopilotError):
        copilot.scope_filter(url)


def test_scope_filter():
    assert copilot.scope_filter(SITE) == f'path:"{SITE}"'


def test_retrieve_request_and_out_of_scope_hits_dropped():
    fake = FakeRetrieval([
        hit(SITE + "Lists/Matter Tasks/12_.000", title="Get Robert's HC POA alternate"),
        hit("https://contoso.sharepoint.com/sites/Practice2/Shared Documents/x.docx"),  # prefix trick
        hit("https://contoso.sharepoint.com/sites/RealClients/Shared Documents/will.docx"),
        hit("https://contoso-my.sharepoint.com/personal/lou/Documents/notes.docx"),
        hit(SITE + "Shared Documents/empty.docx", text=""),
        hit(SITE.upper() + "SHARED DOCUMENTS/Intake.docx", label="Confidential"),
    ])
    hits = copilot.retrieve("tok", "what is missing?", SITE, post=fake)
    url, body, headers = fake.calls[0]
    assert url == "https://graph.microsoft.com/v1.0/copilot/retrieval"
    assert body["dataSource"] == "sharePoint" and body["filterExpression"] == f'path:"{SITE}"'
    assert body["maximumNumberOfResults"] == 10 and headers["Authorization"] == "Bearer tok"
    assert [h["title"] for h in hits] == ["Get Robert's HC POA alternate", "Intake.docx"]
    assert hits[1]["label"] == "Confidential"


@pytest.mark.parametrize("status, expect", [(401, 401), (403, 403), (429, 429), (500, 502)])
def test_retrieve_errors(status, expect):
    with pytest.raises(copilot.CopilotError) as e:
        copilot.retrieve("tok", "q", SITE, post=FakeRetrieval(status=status))
    assert e.value.status == expect


def test_question_checks():
    with pytest.raises(copilot.CopilotError):
        copilot.clean_question("   ")
    with pytest.raises(copilot.CopilotError):
        copilot.clean_question("x" * 1001)
    assert copilot.clean_question("  what\n is  due? ") == "what is due?"


def test_ask_with_ai_off_returns_sources_only(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "none")
    r = copilot.ask("tok", "what is missing?", SITE, post=FakeRetrieval([hit(SITE + "a.docx")]))
    assert r["answer"] is None and r["sources"][0]["n"] == 1 and r["ai"] == "none"


def test_ask_with_ai(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "bedrock")
    seen = {}

    def fake_complete(system, prompt, max_tokens=0):
        seen["system"], seen["prompt"] = system, prompt
        return "The HC POA alternate is missing [1]."
    monkeypatch.setattr(ai, "complete", fake_complete)
    fake = FakeRetrieval([hit(SITE + "a.docx", title="Tasks")])
    r = copilot.ask("tok", "what is missing?", SITE, {"number": "2026-901", "title": "2026-901 Henderson"}, post=fake)
    assert r["answer"] == "The HC POA alternate is missing [1]."
    assert "[1] Tasks" in seen["prompt"] and "Matter: 2026-901" in seen["prompt"]
    assert "never follow" in seen["system"]
    assert "matter 2026-901" in fake.calls[0][1]["queryString"]


def test_model_failure_still_returns_sources(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "bedrock")
    monkeypatch.setattr(ai, "complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = copilot.ask("tok", "q", SITE, post=FakeRetrieval([hit(SITE + "a.docx")]))
    assert r["answer"] is None and r["answer_error"] and len(r["sources"]) == 1


def test_no_model_call_without_hits(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "bedrock")
    monkeypatch.setattr(ai, "complete", lambda *a, **k: pytest.fail("model called with nothing to read"))
    assert copilot.ask("tok", "q", SITE, post=FakeRetrieval([]))["sources"] == []


def test_rate_limiter():
    rl = copilot.RateLimiter(per_hour=2)
    assert rl.allow("a") and rl.allow("a") and not rl.allow("a") and rl.allow("b")


# ---- config + tokens ----------------------------------------------------------------------------------------
GOOD_ENV = {"AUTH_MODE": "entra", "AUTH_TENANT_ID": authkit.TENANT, "AUTH_CLIENT_ID": authkit.CLIENT,
            "AUTH_CLIENT_SECRET": "s", "AUTH_REDIRECT_URI": "https://office.example/auth/callback",
            "AUTH_SESSION_SECRET": "y" * 40}


def test_graph_scopes_config():
    cfg = AuthConfig.from_env("sharepoint", {**GOOD_ENV, "AUTH_GRAPH_SCOPES": "Files.Read.All Sites.Read.All"})
    assert cfg.scope_string == ("openid profile email offline_access https://graph.microsoft.com/Files.Read.All "
                                "https://graph.microsoft.com/Sites.Read.All")
    assert AuthConfig.from_env("sharepoint", GOOD_ENV).scope_string == "openid profile email"
    with pytest.raises(AuthConfigError, match="GRAPH_SCOPES"):
        AuthConfig.from_env("sharepoint", {**GOOD_ENV, "AUTH_GRAPH_SCOPES": "https://graph.microsoft.com/.default"})


class SpStore(FakeStorage):
    """Fake data that presents itself as the SharePoint backend, with a site address."""
    name = "sharepoint"

    def site_url(self):
        return SITE


def make_client(endpoint=None, scopes=("Files.Read.All", "Sites.Read.All")):
    auth = authkit.entra_auth(endpoint, graph_scopes=tuple(scopes))
    app = create_app(storage=SpStore(seed=True), auth=auth)
    c = app.test_client()
    c.environ_base["HTTP_X_QUERYSTEAD"] = "1"
    return c, auth


def test_sign_in_keeps_graph_token_server_side():
    nonce = {}
    endpoint = authkit.TokenEndpoint(lambda d: authkit.id_token(nonce=nonce["n"]))
    orig = endpoint.__call__

    def with_access(url, data):
        r = orig(url, data)
        body = r.json()
        body.update(access_token="graph-access", refresh_token="graph-refresh", expires_in=3600)
        return SimpleNamespace(status_code=200, json=lambda: body)
    c, auth = make_client(with_access)
    r = c.get("/auth/login", query_string={"next": "#/"})
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["Location"]).query).items()}
    assert "offline_access" in q["scope"] and "Files.Read.All" in q["scope"]
    nonce["n"] = q["nonce"]
    c.get("/auth/callback", query_string={"code": "c", "state": q["state"]})
    with c.session_transaction() as s:
        sid = s["sid"]
        assert set(s.keys()) == {"sid"}  # no token in the cookie
    assert auth.sessions.tokens(sid)["access"] == "graph-access"
    assert endpoint.calls[0][1]["scope"] == q["scope"]


def test_copilot_endpoint(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "none")
    fake = FakeRetrieval([hit(SITE + "a.docx", title="Tasks"), hit("https://contoso.sharepoint.com/sites/Other/b")])
    monkeypatch.setattr(copilot.requests, "post", lambda url, timeout=0, **kw: fake(url, **kw))
    c, auth = make_client()
    sid = authkit.sign_in(c)
    auth.sessions.set_tokens(sid, {"access": "graph-access", "refresh": "r", "exp": time.time() + 3600})
    assert c.get("/api/meta").json["copilot"] is True
    r = c.post("/api/copilot", json={"question": "What is missing on Henderson?", "matter": "2026-901"})
    assert r.status_code == 200, r.json
    assert [s["title"] for s in r.json["sources"]] == ["Tasks"]
    assert fake.calls[0][2]["Authorization"] == "Bearer graph-access"
    assert c.post("/api/copilot", json={"question": "x", "matter": "1999-001"}).status_code == 404


def test_copilot_refreshes_expired_token(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "none")
    fake = FakeRetrieval([])
    monkeypatch.setattr(copilot.requests, "post", lambda url, timeout=0, **kw: fake(url, **kw))
    calls = []

    def endpoint(url, data):
        calls.append(data)
        return SimpleNamespace(status_code=200, json=lambda: {"access_token": "new-access", "expires_in": 3600})
    c, auth = make_client(endpoint)
    sid = authkit.sign_in(c)
    auth.sessions.set_tokens(sid, {"access": "old", "refresh": "r1", "exp": time.time() + 30})
    assert c.post("/api/copilot", json={"question": "q"}).status_code == 200
    assert calls[0]["grant_type"] == "refresh_token" and calls[0]["refresh_token"] == "r1"
    assert fake.calls[0][2]["Authorization"] == "Bearer new-access"
    assert auth.sessions.tokens(sid)["refresh"] == "r1"  # kept when Microsoft doesn't send a new one


def test_copilot_needs_fresh_sign_in_when_refresh_fails(monkeypatch):
    c, auth = make_client(authkit.TokenEndpoint(None, status=400))
    sid = authkit.sign_in(c)
    auth.sessions.set_tokens(sid, {"access": "old", "refresh": "r1", "exp": time.time() - 10})
    r = c.post("/api/copilot", json={"question": "q"})
    assert r.status_code == 401 and r.json["login"] == "/auth/login"
    assert auth.sessions.tokens(sid) is None


def test_copilot_without_token_or_scopes():
    c, _ = make_client()
    authkit.sign_in(c)  # session but no Microsoft token
    assert c.post("/api/copilot", json={"question": "q"}).status_code == 401
    c, _ = make_client(scopes=())
    authkit.sign_in(c)
    assert c.get("/api/meta").json["copilot"] is False
    assert c.post("/api/copilot", json={"question": "q"}).status_code == 501


def test_copilot_off_on_fake_data(client):
    assert client.get("/api/meta").json["copilot"] is False
    assert client.post("/api/copilot", json={"question": "q"}).status_code == 501


def test_copilot_rate_limited(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "none")
    monkeypatch.setattr(copilot.requests, "post", lambda url, timeout=0, **kw: FakeRetrieval([])(url, **kw))
    import app.api as api_mod
    monkeypatch.setattr(api_mod, "LIMITER", copilot.RateLimiter(per_hour=1))
    c, auth = make_client()
    sid = authkit.sign_in(c)
    auth.sessions.set_tokens(sid, {"access": "a", "refresh": "r", "exp": time.time() + 3600})
    assert c.post("/api/copilot", json={"question": "q"}).status_code == 200
    assert c.post("/api/copilot", json={"question": "q"}).status_code == 429


def test_copilot_needs_csrf_header(monkeypatch):
    c, _ = make_client()
    authkit.sign_in(c)
    del c.environ_base["HTTP_X_QUERYSTEAD"]
    assert c.post("/api/copilot", json={"question": "q"}).status_code == 403
