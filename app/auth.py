"""Microsoft (Entra ID) sign-in for Querystead office.

Design: the Flask server is the OAuth client ("backend for frontend"). It runs the authorization-code flow with
PKCE as a confidential client against the firm's own tenant, validates the ID token (signature via the tenant's
JWKS, issuer, audience, tenant, nonce, expiry), and keeps only the user's identity in a signed, httpOnly session
cookie that holds only a random session id; the session itself (who, expiry, last seen) lives in server memory,
so logout revokes it and a copied cookie dies with it. No Microsoft token ever reaches the browser. The optional Ask page can request delegated scopes here
and keep the user's tokens server-side.

Every /api/* request (except /api/health) needs a valid session; state-changing requests also need the
``X-Querystead: 1`` header, which a cross-site form or image can't send (CSRF).

Modes (AUTH_MODE):
- ``entra``: Microsoft sign-in. Required config: AUTH_TENANT_ID (a GUID, never common/organizations),
  AUTH_CLIENT_ID, AUTH_CLIENT_SECRET, AUTH_REDIRECT_URI (https, or http://localhost for development),
  AUTH_SESSION_SECRET (32+ characters). Optional: AUTH_ALLOWED_USERS and AUTH_ALLOWED_GROUPS (comma-separated
  Entra object ids of users and groups; never email addresses, which can be reassigned), AUTH_SESSION_HOURS
  (default 8), AUTH_IDLE_MINUTES (default 60), AUTH_POST_LOGOUT_URI, AUTH_GRAPH_SCOPES (delegated Microsoft Graph
  scopes for the optional Ask page, e.g. "Files.Read.All Sites.Read.All"; empty = sign-in only, no tokens kept). With SharePoint storage the sign-in tenant
  must equal MS_TENANT_ID, so one firm's users can never reach another firm's site.
- ``dev``: a clearly labeled bypass for local development. Must be asked for explicitly (AUTH_MODE=dev; ``python
  -m app`` does this for fictional data), is allowed only with STORAGE_BACKEND=fake, and only for requests that
  arrive on a loopback address with a localhost Host header and no proxy headers. Sessions live in memory, so run
  one worker process (the Dockerfile does).
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import jwt
import requests
from flask import Blueprint, current_app, g, jsonify, redirect, request, session
from markupsafe import escape

LOGIN_HOST = "https://login.microsoftonline.com"
SCOPES = "openid profile email"
GRAPH = "https://graph.microsoft.com/"
GRAPH_SCOPE_RE = re.compile(r"^[A-Za-z]+(\.[A-Za-z]+)+$")
REFRESH_MARGIN = 120  # seconds before expiry that we refresh a delegated token


class NeedsSignIn(RuntimeError):
    """The user's delegated Microsoft token is missing or couldn't be refreshed: sign in again."""
PENDING_MAX_AGE = 600  # seconds a sign-in may take between our redirect and Microsoft's callback
CSRF_HEADER = "X-Querystead"
GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
FORWARD_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-IP", "Via")
DEV_USER = {"name": "Dev User (local only)", "username": "dev@localhost", "oid": "dev", "tid": "dev"}

bp = Blueprint("auth", __name__, url_prefix="/auth")


class AuthConfigError(ValueError):
    pass


def _split(value: str | None) -> frozenset:
    return frozenset(v.strip().lower() for v in (value or "").split(",") if v.strip())


@dataclass(frozen=True)
class AuthConfig:
    mode: str
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    redirect_uri: str = ""
    session_secret: str = field(default="", repr=False)
    allowed_users: frozenset = frozenset()
    allowed_groups: frozenset = frozenset()
    session_hours: float = 8.0
    idle_minutes: float = 60.0
    post_logout_uri: str = ""
    graph_scopes: tuple = ()

    @property
    def scope_string(self) -> str:
        if not self.graph_scopes:
            return SCOPES
        return " ".join([SCOPES, "offline_access", *(GRAPH + s for s in self.graph_scopes)])

    @property
    def issuer(self) -> str:
        return f"{LOGIN_HOST}/{self.tenant_id}/v2.0"

    @property
    def secure_cookie(self) -> bool:
        return urlsplit(self.redirect_uri).scheme == "https"  # urlsplit lower-cases the scheme

    @classmethod
    def from_env(cls, storage_name: str, env=None) -> "AuthConfig":
        env = os.environ if env is None else env
        mode = (env.get("AUTH_MODE") or "entra").strip().lower()  # the bypass is never a default
        if mode == "dev":
            cfg = cls(mode="dev")
        elif mode == "entra":
            cfg = cls(
                mode="entra",
                tenant_id=(env.get("AUTH_TENANT_ID") or "").strip(),
                client_id=(env.get("AUTH_CLIENT_ID") or "").strip(),
                client_secret=env.get("AUTH_CLIENT_SECRET") or "",
                redirect_uri=(env.get("AUTH_REDIRECT_URI") or "").strip(),
                session_secret=env.get("AUTH_SESSION_SECRET") or "",
                allowed_users=_split(env.get("AUTH_ALLOWED_USERS")),
                allowed_groups=_split(env.get("AUTH_ALLOWED_GROUPS")),
                session_hours=float(env.get("AUTH_SESSION_HOURS") or 8),
                idle_minutes=float(env.get("AUTH_IDLE_MINUTES") or 60),
                post_logout_uri=(env.get("AUTH_POST_LOGOUT_URI") or "").strip(),
                graph_scopes=tuple((env.get("AUTH_GRAPH_SCOPES") or "").split()),
            )
        else:
            raise AuthConfigError(f"unknown AUTH_MODE {mode!r} (expected entra or dev)")
        cfg.check(storage_name, env.get("MS_TENANT_ID"))
        return cfg

    def check(self, storage_name: str, storage_tenant: str | None = None) -> None:
        if self.mode == "dev":
            if storage_name != "fake":
                raise AuthConfigError("AUTH_MODE=dev is allowed only with fictional data (STORAGE_BACKEND=fake)")
            return
        problems = []
        if not GUID.match(self.tenant_id):
            problems.append("AUTH_TENANT_ID must be the firm's tenant GUID (not common/organizations/consumers)")
        if not GUID.match(self.client_id):
            problems.append("AUTH_CLIENT_ID must be the app registration's client id (a GUID)")
        if not self.client_secret:
            problems.append("AUTH_CLIENT_SECRET is required")
        if len(self.session_secret) < 32:
            problems.append("AUTH_SESSION_SECRET must be at least 32 characters")
        parts = urlsplit(self.redirect_uri)
        local_http = parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")
        if not (parts.scheme == "https" or local_http) or parts.path != "/auth/callback":
            problems.append("AUTH_REDIRECT_URI must be https://<host>/auth/callback (http only for localhost)")
        if not 0 < self.session_hours <= 24:
            problems.append("AUTH_SESSION_HOURS must be between 0 and 24")
        if not 0 < self.idle_minutes <= self.session_hours * 60:
            problems.append("AUTH_IDLE_MINUTES must be positive and no longer than the session")
        if any(not GRAPH_SCOPE_RE.match(x) for x in self.graph_scopes):
            problems.append("AUTH_GRAPH_SCOPES takes Graph permission names like Files.Read.All, space-separated")
        bad = sorted(x for x in self.allowed_users | self.allowed_groups if not GUID.match(x))
        if bad:
            problems.append("AUTH_ALLOWED_USERS/GROUPS take Entra object ids only (got: " + ", ".join(bad) + ")")
        if storage_name == "sharepoint" and storage_tenant and storage_tenant.lower() != self.tenant_id.lower():
            problems.append("AUTH_TENANT_ID must equal MS_TENANT_ID (the tenant that owns the SharePoint site)")
        if problems:
            raise AuthConfigError("; ".join(problems))


class Auth:
    """Holds config plus the two things tests replace: the JWKS client and the token-endpoint POST."""

    def __init__(self, cfg: AuthConfig, jwks_client=None, http_post=None):
        self.cfg = cfg
        self.jwks = jwks_client
        if self.jwks is None and cfg.mode == "entra":
            self.jwks = jwt.PyJWKClient(f"{LOGIN_HOST}/{cfg.tenant_id}/discovery/v2.0/keys",
                                        cache_keys=False, lifespan=3600, timeout=10)  # key set cached 1 h
        self.http_post = http_post or (lambda url, data: requests.post(url, data=data, timeout=15))
        self.sessions = SessionStore()

    # ---- token checks -------------------------------------------------------------------------------------
    def validate_id_token(self, token: str, nonce: str) -> dict:
        """Return the ID token's claims or raise jwt.InvalidTokenError."""
        key = self.jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token, key, algorithms=["RS256"], audience=self.cfg.client_id, issuer=self.cfg.issuer, leeway=60,
            options={"require": ["exp", "iat", "aud", "iss", "sub", "tid", "oid", "nonce"]},
        )
        if claims.get("tid") != self.cfg.tenant_id:
            raise jwt.InvalidTokenError("token is from another tenant")
        if not secrets.compare_digest(str(claims.get("nonce")), nonce):
            raise jwt.InvalidTokenError("nonce mismatch")
        return claims

    def allowed(self, claims: dict) -> tuple[bool, str]:
        """Firm tenant only (checked in validate), then the optional per-firm allow-lists."""
        cfg = self.cfg
        if not cfg.allowed_users and not cfg.allowed_groups:
            return True, ""
        if str(claims.get("oid", "")).lower() in cfg.allowed_users:  # immutable object id, never an address
            return True, ""
        if cfg.allowed_groups:
            if "_claim_names" in claims and "groups" in claims.get("_claim_names", {}):
                return False, "Too many group memberships to check; ask your administrator to add you by name."
            if {str(x).lower() for x in claims.get("groups", [])} & cfg.allowed_groups:
                return True, ""
        return False, "Your account isn't on this firm's list of Querystead office users."

    # ---- delegated Graph token -----------------------------------------------------------------
    @staticmethod
    def _token_record(resp: dict) -> dict | None:
        if not resp.get("access_token"):
            return None
        return {"access": resp["access_token"], "refresh": resp.get("refresh_token"),
                "exp": time.time() + float(resp.get("expires_in", 0))}

    def graph_token(self, sid: str) -> str:
        """The signed-in user's delegated Graph access token, refreshed when close to expiry."""
        if not self.cfg.graph_scopes:
            raise NeedsSignIn("Microsoft Graph access isn't turned on (AUTH_GRAPH_SCOPES)")
        tok = self.sessions.tokens(sid)
        if not tok:
            raise NeedsSignIn("no Microsoft token in this session")
        if tok["exp"] - REFRESH_MARGIN > time.time():
            return tok["access"]
        if not tok.get("refresh"):
            raise NeedsSignIn("token expired")
        try:
            r = self.http_post(f"{LOGIN_HOST}/{self.cfg.tenant_id}/oauth2/v2.0/token", {
                "client_id": self.cfg.client_id, "client_secret": self.cfg.client_secret,
                "grant_type": "refresh_token", "refresh_token": tok["refresh"], "scope": self.cfg.scope_string,
            })
            new = self._token_record(r.json()) if r.status_code == 200 else None
        except (requests.RequestException, ValueError):
            new = None
        if not new:
            self.sessions.set_tokens(sid, None)
            raise NeedsSignIn("couldn't refresh the Microsoft token")
        new["refresh"] = new["refresh"] or tok["refresh"]
        self.sessions.set_tokens(sid, new)
        return new["access"]


class SessionStore:
    """Signed-in sessions in server memory, keyed by a random id that is the only thing in the cookie.
    Logout and expiry delete the entry, so an old cookie stops working. Delegated tokens for the Ask page are kept here."""

    def __init__(self):
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self, user: dict, max_seconds: float) -> str:
        sid = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._data = {k: v for k, v in self._data.items() if v["exp"] > now}  # prune
            self._data[sid] = {"user": user, "exp": now + max_seconds, "seen": now}
        return sid

    def get(self, sid, idle_seconds: float) -> dict | None:
        if not isinstance(sid, str):
            return None
        now = time.time()
        with self._lock:
            entry = self._data.get(sid)
            if not entry:
                return None
            if entry["exp"] < now or now - entry["seen"] > idle_seconds:
                del self._data[sid]
                return None
            entry["seen"] = now
            return entry["user"]

    def set_tokens(self, sid: str, tokens: dict | None) -> None:
        with self._lock:
            if sid in self._data:
                self._data[sid]["tokens"] = tokens

    def tokens(self, sid) -> dict | None:
        with self._lock:
            entry = self._data.get(sid) if isinstance(sid, str) else None
            return dict(entry["tokens"]) if entry and entry.get("tokens") else None

    def drop(self, sid) -> None:
        with self._lock:
            self._data.pop(sid, None) if isinstance(sid, str) else None


def init_app(app, storage_name: str, auth: Auth | None = None, storage_tenant: str | None = None) -> None:
    auth = auth or Auth(AuthConfig.from_env(storage_name))
    cfg = auth.cfg
    cfg.check(storage_name, storage_tenant or os.getenv("MS_TENANT_ID"))
    app.extensions["qo_auth"] = auth
    app.config.update(
        SECRET_KEY=cfg.session_secret if cfg.mode == "entra" else secrets.token_urlsafe(32),
        SESSION_COOKIE_NAME="qo_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",  # Lax, not Strict: Microsoft's callback is a top-level cross-site redirect
        SESSION_COOKIE_SECURE=cfg.secure_cookie,
    )
    app.register_blueprint(bp)


def _auth() -> Auth:
    return current_app.extensions["qo_auth"]


# ---- request guards ---------------------------------------------------------------------------------------
def _is_local_request() -> bool:
    if any(request.headers.get(h) for h in FORWARD_HEADERS):
        return False
    try:
        if not ipaddress.ip_address(request.remote_addr or "").is_loopback:
            return False
    except ValueError:
        return False
    return urlsplit("//" + request.host).hostname in LOCAL_HOSTS


def csrf_ok() -> bool:
    return request.method in ("GET", "HEAD", "OPTIONS") or request.headers.get(CSRF_HEADER) == "1"


def current_user() -> dict | None:
    """The signed-in user for this request, or None. Also enforces expiry and the allow-lists every time."""
    auth = _auth()
    if auth.cfg.mode == "dev":
        return dict(DEV_USER) if _is_local_request() else None
    sid = session.get("sid")
    user = auth.sessions.get(sid, auth.cfg.idle_minutes * 60)
    if not user:
        return None
    ok, _ = auth.allowed(user.get("claims", {}))
    if user.get("tid") != auth.cfg.tenant_id or not ok:
        auth.sessions.drop(sid)
        return None
    return user


def require_user():
    """before_request hook for the API blueprint. Returns a response to stop the request, or None."""
    if request.endpoint == "api.health":
        return None
    if not csrf_ok():
        return jsonify(error="Missing request header."), 403
    user = current_user()
    if not user:
        mode = _auth().cfg.mode
        msg = "Please sign in." if mode == "entra" else "The dev sign-in bypass works only on this computer."
        return jsonify(error=msg, login="/auth/login"), 401
    g.user = user
    g.sid = session.get("sid")
    return None


def public_user(user: dict) -> dict:
    return {"name": user.get("name") or user.get("username"), "username": user.get("username"),
            "mode": _auth().cfg.mode}


# ---- routes -----------------------------------------------------------------------------------------------
def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _safe_next(value: str | None) -> str:
    """Only in-app hash routes, e.g. '#/matters/2026-901'; anything else goes to the matter list."""
    value = value or ""
    return value if re.fullmatch(r"#/[A-Za-z0-9/_.~%-]*", value) else ""


def _page(title: str, message: str, status: int):
    html = (f"<!doctype html><meta charset=utf-8><title>{escape(title)}</title>"
            "<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;line-height:1.5'>"
            f"<h1 style='font-size:1.4rem'>{escape(title)}</h1><p>{escape(message)}</p>"
            "<p><a href='/'>Back to Querystead office</a></p></body>")
    return html, status, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


@bp.get("/login")
def login():
    cfg = _auth().cfg
    nxt = _safe_next(request.args.get("next"))
    if cfg.mode == "dev":
        return redirect("/" + nxt)
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    session["pending"] = {"state": state, "nonce": nonce, "verifier": verifier, "next": nxt, "t": time.time()}
    params = {
        "client_id": cfg.client_id, "response_type": "code", "redirect_uri": cfg.redirect_uri,
        "response_mode": "query", "scope": cfg.scope_string, "state": state, "nonce": nonce,
        "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    resp = redirect(f"{LOGIN_HOST}/{cfg.tenant_id}/oauth2/v2.0/authorize?{urlencode(params)}")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/callback")
def callback():
    auth = _auth()
    cfg = auth.cfg
    if cfg.mode == "dev":
        return redirect("/")
    pending = session.pop("pending", None)  # one use only, whatever happens next
    if request.args.get("error"):
        return _page("Sign-in didn't finish", request.args.get("error_description") or request.args["error"], 401)
    if not isinstance(pending, dict) or time.time() - float(pending.get("t", 0)) > PENDING_MAX_AGE:
        return _page("Sign-in expired", "Please start the sign-in again.", 400)
    if not secrets.compare_digest(str(request.args.get("state", "")), str(pending.get("state"))):
        return _page("Sign-in didn't match", "Please start the sign-in again.", 400)
    code = request.args.get("code")
    if not code:
        return _page("Sign-in didn't finish", "Microsoft sent no authorization code.", 400)

    status = None
    try:
        r = auth.http_post(f"{LOGIN_HOST}/{cfg.tenant_id}/oauth2/v2.0/token", {
            "client_id": cfg.client_id, "client_secret": cfg.client_secret, "grant_type": "authorization_code",
            "code": code, "redirect_uri": cfg.redirect_uri, "code_verifier": pending["verifier"], "scope": cfg.scope_string,
        })
        status = r.status_code
        tokens = r.json() if status == 200 else {}
    except (requests.RequestException, ValueError):
        tokens = {}
    if not tokens.get("id_token"):
        current_app.logger.warning("token exchange failed (status %s)", status)
        return _page("Sign-in didn't finish", "Microsoft didn't confirm the sign-in. Please try again.", 401)

    try:
        claims = auth.validate_id_token(tokens["id_token"], pending["nonce"])
    except jwt.PyJWTError as e:
        current_app.logger.warning("rejected ID token: %s", e)
        return _page("Sign-in refused", "That sign-in couldn't be verified for this firm.", 403)
    ok, why = auth.allowed(claims)
    if not ok:
        return _page("No access", why, 403)

    auth.sessions.drop(session.get("sid"))
    session.clear()  # new session id on every sign-in (no fixation)
    keep = {k: claims[k] for k in ("oid", "groups") if k in claims}
    user = {
        "oid": claims["oid"], "tid": claims["tid"], "name": claims.get("name") or claims.get("preferred_username"),
        "username": claims.get("preferred_username") or claims.get("email") or "", "claims": keep,
    }
    session["sid"] = auth.sessions.create(user, cfg.session_hours * 3600)
    if cfg.graph_scopes:  # kept server-side only, for the Copilot panel; never sent to the browser
        auth.sessions.set_tokens(session["sid"], auth._token_record(tokens))
    current_app.logger.info("signed in: %s", user["username"])
    return redirect("/" + _safe_next(pending.get("next")))


@bp.post("/logout")
def logout():
    if not csrf_ok():
        return jsonify(error="Missing request header."), 403
    auth = _auth()
    cfg = auth.cfg
    auth.sessions.drop(session.get("sid"))
    session.clear()
    if cfg.mode == "dev":
        return jsonify(logout_url="/")
    back = cfg.post_logout_uri or f"{urlsplit(cfg.redirect_uri).scheme}://{urlsplit(cfg.redirect_uri).netloc}/"
    return jsonify(logout_url=f"{LOGIN_HOST}/{cfg.tenant_id}/oauth2/v2.0/logout?"
                              + urlencode({"post_logout_redirect_uri": back}))
