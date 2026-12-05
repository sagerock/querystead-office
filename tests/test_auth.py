"""Microsoft sign-in (app/auth.py): config refusals, the dev bypass, CSRF, the PKCE flow and ID-token checks."""
import base64
import hashlib
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

import authkit
from app import create_app
from app.auth import AuthConfig, AuthConfigError
from app.storage.fake import FakeStorage

GOOD_ENV = {"AUTH_MODE": "entra", "AUTH_TENANT_ID": authkit.TENANT, "AUTH_CLIENT_ID": authkit.CLIENT,
            "AUTH_CLIENT_SECRET": "s", "AUTH_REDIRECT_URI": "https://office.example/auth/callback",
            "AUTH_SESSION_SECRET": "y" * 40}


def app_client(auth=None):
    app = create_app(storage=FakeStorage(seed=True), auth=auth)
    app.config["TESTING"] = True
    c = app.test_client()
    c.environ_base["HTTP_X_QUERYSTEAD"] = "1"
    return c


# ---- config -------------------------------------------------------------------------------------------------
def test_bypass_is_never_the_default():
    for storage in ("fake", "sharepoint"):
        with pytest.raises(AuthConfigError):  # defaults to Microsoft sign-in, which isn't configured here
            AuthConfig.from_env(storage, {})
    assert AuthConfig.from_env("fake", {"AUTH_MODE": "dev"}).mode == "dev"


def test_sign_in_tenant_must_match_sharepoint_tenant():
    with pytest.raises(AuthConfigError, match="MS_TENANT_ID"):
        AuthConfig.from_env("sharepoint", {**GOOD_ENV, "MS_TENANT_ID": authkit.OTHER_TENANT})
    assert AuthConfig.from_env("sharepoint", {**GOOD_ENV, "MS_TENANT_ID": authkit.TENANT.upper()})
    sp = SimpleNamespace(name="sharepoint", tenant_id=authkit.OTHER_TENANT)
    with pytest.raises(AuthConfigError, match="MS_TENANT_ID"):  # also when the Auth object is built in code
        create_app(storage=sp, auth=authkit.entra_auth())


def test_uppercase_https_still_secure_cookie():
    cfg = AuthConfig.from_env("fake", {**GOOD_ENV, "AUTH_REDIRECT_URI": "HTTPS://office.example/auth/callback"})
    assert cfg.secure_cookie


def test_allow_lists_take_object_ids_only():
    with pytest.raises(AuthConfigError, match="object ids"):
        AuthConfig.from_env("sharepoint", {**GOOD_ENV, "AUTH_ALLOWED_USERS": "avery@firm.example"})


def test_dev_bypass_refused_with_real_data():
    with pytest.raises(AuthConfigError, match="fictional"):
        AuthConfig.from_env("sharepoint", {"AUTH_MODE": "dev"})


def test_good_entra_config():
    cfg = AuthConfig.from_env("sharepoint", {**GOOD_ENV, "AUTH_ALLOWED_USERS": authkit.AVERY_OID.upper()})
    assert cfg.secure_cookie and cfg.allowed_users == {authkit.AVERY_OID}
    assert "client_secret" not in repr(cfg) and "session_secret" not in repr(cfg)  # secrets never logged


@pytest.mark.parametrize("over, msg", [
    ({"AUTH_TENANT_ID": "common"}, "tenant GUID"),
    ({"AUTH_TENANT_ID": "organizations"}, "tenant GUID"),
    ({"AUTH_CLIENT_SECRET": ""}, "CLIENT_SECRET"),
    ({"AUTH_SESSION_SECRET": "short"}, "SESSION_SECRET"),
    ({"AUTH_REDIRECT_URI": "http://office.example/auth/callback"}, "REDIRECT_URI"),
    ({"AUTH_REDIRECT_URI": "https://office.example/elsewhere"}, "REDIRECT_URI"),
    ({"AUTH_MODE": "none"}, "AUTH_MODE"),
])
def test_bad_entra_config_refused(over, msg):
    with pytest.raises(AuthConfigError, match=msg):
        AuthConfig.from_env("sharepoint", {**GOOD_ENV, **over})


def test_localhost_http_redirect_allowed_but_cookie_not_secure():
    cfg = AuthConfig.from_env("fake", {**GOOD_ENV, "AUTH_REDIRECT_URI": "http://localhost:5070/auth/callback"})
    assert not cfg.secure_cookie


# ---- dev bypass ---------------------------------------------------------------------------------------------
def test_dev_bypass_on_localhost(client):
    me = client.get("/api/me").json["user"]
    assert me["mode"] == "dev" and "local only" in me["name"]


@pytest.mark.parametrize("environ", [
    {"REMOTE_ADDR": "10.0.0.5"},
    {"HTTP_HOST": "office.example"},
    {"HTTP_X_FORWARDED_FOR": "203.0.113.9"},
    {"HTTP_FORWARDED": "for=203.0.113.9"},
    {"HTTP_X_FORWARDED_HOST": "public.example"},
    {"HTTP_X_REAL_IP": "203.0.113.9"},
    {"HTTP_VIA": "1.1 proxy"},
])
def test_dev_bypass_never_off_localhost(client, environ):
    r = client.get("/api/matters", environ_overrides=environ)
    assert r.status_code == 401


def test_notes_author_is_signed_in_user(client):
    r = client.post("/api/matters/2026-901/notes", json={"subject": "Call", "author": "Someone Else"})
    assert r.json["item"]["author"] == "Dev User (local only)"
    nid = r.json["item"]["id"]
    assert client.patch(f"/api/matters/2026-901/notes/{nid}", json={"body": "more"}).status_code == 403


def test_conflict_checked_by_is_the_signed_in_user():
    c = app_client(authkit.entra_auth())
    authkit.sign_in(c)
    m = c.post("/api/matters", json={"client": "Ida Park", "matter_type": "Estate plan - will",
                                     "conflict_checked_on": "2026-11-12",
                                     "conflict_checked_by": "Someone Else"}).json["matter"]
    assert m["conflict_checked_by"] == "Avery Quinn"
    n = m["number"]
    authkit.sign_in(c, name="Bob Stone", oid=authkit.BOB_OID)
    # Bob edits something else and resends the form as-is: the check stays Avery's
    m = c.patch(f"/api/matters/{n}", json={"next_step": "Call", "conflict_checked_on": "2026-11-12",
                                          "conflict_checked_by": "Bob Stone"}).json["matter"]
    assert m["conflict_checked_by"] == "Avery Quinn"
    # a checker-only change is ignored, never a dated check with no checker
    m = c.patch(f"/api/matters/{n}", json={"conflict_checked_by": None}).json["matter"]
    assert m["conflict_checked_by"] == "Avery Quinn"
    # Bob records a new check date: now it's his
    m = c.patch(f"/api/matters/{n}", json={"conflict_checked_on": "2026-11-13"}).json["matter"]
    assert m["conflict_checked_by"] == "Bob Stone"
    m = c.patch(f"/api/matters/{n}", json={"conflict_checked_on": None}).json["matter"]
    assert m["conflict_checked_by"] is None


def test_timekeeper_defaults_to_user_but_can_be_set(client):
    t = client.post("/api/matters/2026-901/time", json={"description": "Draft", "hours": 1}).json["item"]
    assert t["timekeeper"] == "Dev User (local only)"
    t = client.post("/api/matters/2026-901/time",
                    json={"description": "Draft", "hours": 1, "timekeeper": "Avery"}).json["item"]
    assert t["timekeeper"] == "Avery"


# ---- CSRF ---------------------------------------------------------------------------------------------------
def test_writes_need_the_header(client):
    del client.environ_base["HTTP_X_QUERYSTEAD"]
    assert client.get("/api/matters").status_code == 200
    assert client.post("/api/matters/2026-901/notes", json={"subject": "x"}).status_code == 403
    assert client.patch("/api/matters/2026-901", json={"next_step": "x"}).status_code == 403
    assert client.post("/auth/logout").status_code == 403


# ---- entra: guard -------------------------------------------------------------------------------------------
def test_api_needs_sign_in():
    c = app_client(authkit.entra_auth())
    assert c.get("/api/health").status_code == 200
    for path in ("/api/me", "/api/meta", "/api/matters", "/api/matters/2026-901", "/api/conflicts?name=x"):
        r = c.get(path)
        assert r.status_code == 401 and r.json["login"] == "/auth/login", path
    assert c.post("/api/matters", json={"client": "X"}).status_code == 401


def test_signed_in_user_reaches_api():
    c = app_client(authkit.entra_auth())
    authkit.sign_in(c)
    assert c.get("/api/me").json["user"] == {"name": "Avery Quinn", "username": "avery@firm.example",
                                             "mode": "entra"}
    note = c.post("/api/matters/2026-901/notes", json={"subject": "Call"}).json["item"]
    assert note["author"] == "Avery Quinn"


def test_expired_session_refused():
    c = app_client(authkit.entra_auth())
    authkit.sign_in(c, exp_in=-1)
    assert c.get("/api/matters").status_code == 401


def test_session_from_other_tenant_refused():
    c = app_client(authkit.entra_auth())
    authkit.sign_in(c, tid=authkit.OTHER_TENANT)
    assert c.get("/api/matters").status_code == 401


def test_allow_list_rechecked_every_request():
    c = app_client(authkit.entra_auth(allowed_users=frozenset({authkit.BOB_OID})))
    authkit.sign_in(c)  # avery, not on the list
    assert c.get("/api/matters").status_code == 401


def test_idle_session_expires():
    c = app_client(authkit.entra_auth(idle_minutes=1))
    sid = authkit.sign_in(c)
    c.application.extensions["qo_auth"].sessions._data[sid]["seen"] -= 120
    assert c.get("/api/matters").status_code == 401


def test_forged_or_unknown_session_id_refused():
    c = app_client(authkit.entra_auth())
    with c.session_transaction() as s:
        s["sid"] = "made-up"
    assert c.get("/api/matters").status_code == 401


def test_dev_bypass_not_available_in_entra_mode():
    c = app_client(authkit.entra_auth())
    assert c.get("/api/matters").status_code == 401  # localhost alone is not enough


# ---- entra: the flow ----------------------------------------------------------------------------------------
def start_login(c, nxt="#/matters/2026-901"):
    r = c.get("/auth/login", query_string={"next": nxt})
    assert r.status_code == 302
    url = urlsplit(r.headers["Location"])
    return url, {k: v[0] for k, v in parse_qs(url.query).items()}


def pending(c):
    with c.session_transaction() as s:
        return dict(s["pending"])


def test_login_redirects_to_firm_tenant_with_pkce():
    c = app_client(authkit.entra_auth())
    url, q = start_login(c)
    assert url.netloc == "login.microsoftonline.com"
    assert url.path == f"/{authkit.TENANT}/oauth2/v2.0/authorize"
    assert q["client_id"] == authkit.CLIENT and q["response_type"] == "code"
    assert q["code_challenge_method"] == "S256" and q["scope"] == "openid profile email"
    p = pending(c)
    assert q["state"] == p["state"] and q["nonce"] == p["nonce"]
    expect = base64.urlsafe_b64encode(hashlib.sha256(p["verifier"].encode()).digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == expect and p["next"] == "#/matters/2026-901"


@pytest.mark.parametrize("nxt", ["https://evil.example", "//evil.example", "/api/matters", "#/x\"><script>"])
def test_login_next_only_in_app_routes(nxt):
    c = app_client(authkit.entra_auth())
    start_login(c, nxt)
    assert pending(c)["next"] == ""


def finish(c, state=None, code="the-code"):
    _, q = start_login(c)
    return c.get("/auth/callback", query_string={"code": code, "state": state or q["state"]}), q


def test_full_sign_in():
    endpoint = authkit.TokenEndpoint(lambda data: authkit.id_token(nonce=NONCE[0]))
    c = app_client(authkit.entra_auth(endpoint))
    _, q = start_login(c)
    NONCE[0] = q["nonce"]
    verifier = pending(c)["verifier"]
    r = c.get("/auth/callback", query_string={"code": "the-code", "state": q["state"]})
    assert r.status_code == 302 and r.headers["Location"] == "/#/matters/2026-901"
    url, sent = endpoint.calls[0]
    assert url == f"https://login.microsoftonline.com/{authkit.TENANT}/oauth2/v2.0/token"
    assert sent["code"] == "the-code" and sent["code_verifier"] == verifier
    assert sent["grant_type"] == "authorization_code" and sent["client_secret"] == "s3cret"
    assert c.get("/api/me").json["user"]["name"] == "Avery Quinn"
    with c.session_transaction() as s:
        assert set(s.keys()) == {"sid"}  # the cookie carries only a random session id
    set_cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie and "SameSite=Lax" in set_cookie
    # the callback can't be replayed
    r2 = c.get("/auth/callback", query_string={"code": "the-code", "state": q["state"]})
    assert r2.status_code == 400


NONCE = [""]


def run_callback(token_kwargs, auth_over=None, use_nonce=True):
    def make(_data):
        kw = dict(token_kwargs)
        if use_nonce:
            kw.setdefault("nonce", NONCE[0])
        return authkit.id_token(**kw)
    c = app_client(authkit.entra_auth(authkit.TokenEndpoint(make), **(auth_over or {})))
    _, q = start_login(c)
    NONCE[0] = q["nonce"]
    r = c.get("/auth/callback", query_string={"code": "c", "state": q["state"]})
    return c, r


@pytest.mark.parametrize("kwargs", [
    {"iss": f"https://login.microsoftonline.com/{authkit.OTHER_TENANT}/v2.0"},
    {"iss": f"https://login.microsoftonline.com/{authkit.OTHER_TENANT}/v2.0", "tid": authkit.OTHER_TENANT},
    {"tid": authkit.OTHER_TENANT},
    {"aud": "00000000-0000-0000-0000-000000000000"},
    {"exp": int(time.time()) - 3600},
    {"nonce": "not-the-nonce"},
    {"key": authkit.WRONG_KEY},
    {"kid": "unknown-kid"},
    {"oid": None},
    {"tid": None},
])
def test_bad_id_tokens_refused(kwargs):
    c, r = run_callback(kwargs)
    assert r.status_code == 403, kwargs
    assert c.get("/api/matters").status_code == 401


def test_hs256_token_signed_with_client_secret_refused():
    c, r = run_callback({"key": "s3cret" * 6, "alg": "HS256"})
    assert r.status_code == 403


def test_bad_state_refused():
    c = app_client(authkit.entra_auth(authkit.TokenEndpoint(lambda d: authkit.id_token())))
    r, _ = finish(c, state="forged")
    assert r.status_code == 400
    assert c.get("/api/matters").status_code == 401


def test_stale_login_refused():
    c = app_client(authkit.entra_auth(authkit.TokenEndpoint(lambda d: authkit.id_token())))
    _, q = start_login(c)
    with c.session_transaction() as s:
        s["pending"] = {**s["pending"], "t": time.time() - 3600}
    assert c.get("/auth/callback", query_string={"code": "c", "state": q["state"]}).status_code == 400


def test_callback_without_login_refused():
    c = app_client(authkit.entra_auth())
    assert c.get("/auth/callback", query_string={"code": "c", "state": "s"}).status_code == 400


def test_microsoft_error_shown_escaped():
    c = app_client(authkit.entra_auth())
    start_login(c)
    r = c.get("/auth/callback", query_string={"error": "access_denied", "error_description": "<b>nope</b>"})
    assert r.status_code == 401 and b"<b>nope" not in r.data and b"&lt;b&gt;nope" in r.data


def test_token_endpoint_failure():
    c = app_client(authkit.entra_auth(authkit.TokenEndpoint(None, status=400)))
    r, _ = finish(c)
    assert r.status_code == 401 and c.get("/api/matters").status_code == 401


def test_allow_list_at_sign_in():
    c, r = run_callback({}, {"allowed_users": frozenset({authkit.BOB_OID})})
    assert r.status_code == 403
    c, r = run_callback({}, {"allowed_users": frozenset({authkit.AVERY_OID})})
    assert r.status_code == 302 and c.get("/api/matters").status_code == 200


def test_email_on_the_list_does_not_grant_access():
    # Bob's token carries an allowed person's address: only the object id counts.
    c, r = run_callback({"oid": authkit.BOB_OID, "preferred_username": "avery@firm.example",
                         "email": "avery@firm.example"}, {"allowed_users": frozenset({authkit.AVERY_OID})})
    assert r.status_code == 403


def test_allowed_group():
    g = "0c0c0c0c-0000-4000-8000-00000000c003"
    c, r = run_callback({"groups": [g]}, {"allowed_groups": frozenset({g})})
    assert r.status_code == 302 and c.get("/api/matters").status_code == 200
    c, r = run_callback({"groups": ["other"]}, {"allowed_groups": frozenset({g})})
    assert r.status_code == 403
    c, r = run_callback({"_claim_names": {"groups": "src1"}}, {"allowed_groups": frozenset({g})})
    assert r.status_code == 403


def test_logout():
    c = app_client(authkit.entra_auth())
    authkit.sign_in(c)
    r = c.post("/auth/logout")
    url = urlsplit(r.json["logout_url"])
    assert url.path == f"/{authkit.TENANT}/oauth2/v2.0/logout"
    assert parse_qs(url.query)["post_logout_redirect_uri"] == ["http://localhost:5070/"]
    assert c.get("/api/matters").status_code == 401


def test_cookie_copied_before_logout_is_dead_after():
    c = app_client(authkit.entra_auth())
    authkit.sign_in(c)
    with c.session_transaction() as s:
        stolen = dict(s)
    c.post("/auth/logout")
    with c.session_transaction() as s:
        s.update(stolen)  # replay the old cookie contents
    assert c.get("/api/matters").status_code == 401


def test_new_session_id_on_each_sign_in():
    endpoint = authkit.TokenEndpoint(lambda data: authkit.id_token(nonce=NONCE[0]))
    c = app_client(authkit.entra_auth(endpoint))
    old = authkit.sign_in(c)
    _, q = start_login(c)
    NONCE[0] = q["nonce"]
    c.get("/auth/callback", query_string={"code": "c", "state": q["state"]})
    with c.session_transaction() as s:
        assert s["sid"] != old
    assert c.application.extensions["qo_auth"].sessions.get(old, 3600) is None
