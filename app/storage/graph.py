"""Minimal Microsoft Graph client: token caching, paging, throttling retries. No SDK dependency.

Secrets are read from the environment by name and never logged.
"""
import os
import threading
import time

import requests

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"


class GraphError(RuntimeError):
    def __init__(self, status: int, code: str, message: str, method: str = "", path: str = ""):
        super().__init__(f"Graph {method} {path} -> {status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


class ClientCredentials:
    """App-only token for the firm's own app registration (Sites.Selected + a grant on one site)."""

    def __init__(self, tenant: str | None = None, client_id: str | None = None, secret: str | None = None,
                 session=None):
        self.tenant = tenant or os.getenv("MS_TENANT_ID")
        self.client_id = client_id or os.getenv("MS_CLIENT_ID")
        self._secret = secret or os.getenv("MS_CLIENT_SECRET")
        missing = [n for n, v in (("MS_TENANT_ID", self.tenant), ("MS_CLIENT_ID", self.client_id),
                                  ("MS_CLIENT_SECRET", self._secret)) if not v]
        if missing:
            raise RuntimeError(f"SharePoint backend needs {', '.join(missing)} in the environment")
        self._session = session or requests.Session()
        self._token, self._expires = None, 0.0
        self._lock = threading.Lock()

    def __call__(self) -> str:
        with self._lock:
            if self._token and time.time() < self._expires - 300:
                return self._token
            r = self._session.post(f"{LOGIN}/{self.tenant}/oauth2/v2.0/token", data={
                "client_id": self.client_id, "client_secret": self._secret,
                "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"}, timeout=20)
            if r.status_code != 200:
                raise GraphError(r.status_code, "token", "could not get an app token (check app registration)")
            body = r.json()
            self._token = body["access_token"]
            self._expires = time.time() + int(body.get("expires_in", 3599))
            return self._token


class Graph:
    def __init__(self, token, session=None, max_retries: int = 4):
        """token: a callable returning a bearer token (e.g. ClientCredentials())."""
        self._token = token
        self._session = session or requests.Session()
        self._max_retries = max_retries

    def request(self, method: str, path: str, json=None, headers=None, allow=()):
        """One call. Returns parsed JSON (or None for 204). Statuses in `allow` return None instead of raising."""
        url = path if path.startswith("http") else GRAPH + path
        for attempt in range(self._max_retries + 1):
            h = {"Authorization": f"Bearer {self._token()}", "Accept": "application/json", **(headers or {})}
            r = self._session.request(method, url, json=json, headers=h, timeout=30)
            if r.status_code in (429, 503, 504) and attempt < self._max_retries:
                time.sleep(min(float(r.headers.get("Retry-After", 2 ** attempt)), 30))
                continue
            break
        if r.status_code in allow:
            return None
        if r.status_code >= 400:
            try:
                err = r.json().get("error", {})
            except ValueError:
                err = {}
            raise GraphError(r.status_code, err.get("code", ""), err.get("message", r.text[:200]), method,
                             path.split("?")[0])
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def get_all(self, path, headers=None) -> list:
        """GET a collection, following @odata.nextLink."""
        out, url = [], path
        while url:
            page = self.request("GET", url, headers=headers)
            out.extend(page.get("value", []))
            url = page.get("@odata.nextLink")
        return out
