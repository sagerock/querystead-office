"""SharePoint backend through Microsoft Graph v1.0.

Auth: app-only (client credentials) for the firm's own app registration, with the Sites.Selected application
permission and a "write" grant on the one practice site. Secrets come from the environment by name:
MS_TENANT_ID, MS_CLIENT_ID, MS_CLIENT_SECRET. The app can't see anything else in the tenant.

Site: SHAREPOINT_SITE_ID, or SHAREPOINT_HOST + SHAREPOINT_SITE_PATH (e.g. contoso.sharepoint.com +
sites/Practice). The lists and columns must exist first: run scripts/provision_sharepoint.py once.

Calls (site id and list ids are looked up once and cached):
  GET   /sites/{host}:/{site-path}?$select=id,webUrl
  GET   /sites/{site}/lists?$select=id,displayName
  GET   /sites/{site}/lists/{list}/items?$expand=fields($select=...)&$top=999[&$filter=fields/MatterNumber eq '..']
  GET   /sites/{site}/lists/{list}/items/{id}?$expand=fields($select=...)
  POST  /sites/{site}/lists/{list}/items                     {"fields": {...}}
  PATCH /sites/{site}/lists/{list}/items/{id}/fields         {...}
  DELETE /sites/{site}/lists/{list}/items/{id}               (only used by tests and cleanup scripts)
  POST  /sites/{site}/drive/root:/{parent}:/children         {"name", "folder": {}, conflictBehavior "fail"}
  GET   /sites/{site}/drive/root:/{path}?$select=webUrl

Dates: date-only columns are written as noon UTC on that date ("2026-11-06T12:00:00Z"), which is the same
calendar date in every US time zone, and read back by trimming to YYYY-MM-DD (SharePoint returns local
midnight in UTC, e.g. "2026-11-06T08:00:00Z" for a Pacific-time site). Date-and-time columns are UTC ISO 8601.
"""
import threading
import urllib.parse
from datetime import datetime, timezone

from . import schema
from .base import NotFound, Storage
from .graph import ClientCredentials, Graph, GraphError

# Filters the server can do with $filter (indexed columns). Anything else is filtered here.
_SERVER_FILTERABLE = {"number", "matter_number"}
_NON_INDEXED_OK = {"Prefer": "HonorNonIndexedQueriesWarningMayFailRandomly"}


# ---- field mapping (pure functions, unit-tested) ---------------------------------------------------------

def to_sp(entity: str, record: dict, clear_nones: bool = False) -> dict:
    """App fields -> SharePoint column values. None is dropped (create) or sent as null (update)."""
    cols, types = schema.COLUMNS[entity], schema.TYPES[entity]
    out = {}
    for field, value in record.items():
        if field == "id":
            continue
        if field not in cols:
            raise KeyError(f"unknown field for {entity}: {field}")
        name = cols[field]
        if value is None:
            if clear_nones:
                out[name] = None
            continue
        t = types[field]
        if t == "date":
            value = f"{str(value)[:10]}T12:00:00Z"
        elif t == "datetime":
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.astimezone()
            value = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif t in ("currency", "number"):
            value = float(value)
        elif t == "boolean":
            value = bool(value)
        out[name] = value
    return out


def from_sp(entity: str, item: dict) -> dict:
    """A Graph listItem (with expanded fields) -> app record with every schema field (missing = None)."""
    fields = item.get("fields", {})
    rec = {"id": int(item.get("id") or fields.get("id"))}
    for col in schema.SCHEMA[entity]:
        v = fields.get(col.name)
        if v == "":
            v = None
        if v is not None:
            if col.type == "date":
                v = str(v)[:10]
            elif col.type in ("currency", "number"):
                v = float(v)
            elif col.type == "boolean":
                v = bool(v)
        rec[col.field] = v
    return rec


def _odata_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _path(p: str) -> str:
    return urllib.parse.quote(p.strip("/"), safe="/")


# ---- backend ---------------------------------------------------------------------------------------------

class SharePointStorage(Storage):
    name = "sharepoint"

    def __init__(self, host: str | None = None, site_path: str | None = None, site_id: str | None = None,
                 graph: Graph | None = None):
        self.host, self.site_path, self._site_id = host, site_path, site_id
        self._graph = graph
        self._list_ids: dict[str, str] = {}
        self._lock = threading.Lock()

    @property
    def graph(self) -> Graph:
        if self._graph is None:
            self._graph = Graph(ClientCredentials())
        return self._graph

    @property
    def site_id(self) -> str:
        if not self._site_id:
            if not (self.host and self.site_path):
                raise RuntimeError("Set SHAREPOINT_SITE_ID, or SHAREPOINT_HOST and SHAREPOINT_SITE_PATH")
            self._site_id = self.graph.get(f"/sites/{self.host}:/{_path(self.site_path)}?$select=id")["id"]
        return self._site_id

    def site_url(self) -> str | None:
        if not getattr(self, "_site_url", None):
            url = self.graph.get(f"/sites/{self.site_id}?$select=webUrl").get("webUrl") or ""
            self._site_url = url.rstrip("/") + "/"
        return self._site_url

    def _list(self, entity: str) -> str:
        with self._lock:
            if not self._list_ids:
                for L in self.graph.get_all(f"/sites/{self.site_id}/lists?$select=id,displayName"):
                    self._list_ids[L["displayName"]] = L["id"]
            name = schema.LISTS[entity]
            if name not in self._list_ids:
                raise RuntimeError(f"List {name!r} is missing on the site; run scripts/provision_sharepoint.py")
            return self._list_ids[name]

    def _items_path(self, entity: str) -> str:
        return f"/sites/{self.site_id}/lists/{self._list(entity)}/items"

    @staticmethod
    def _select(entity: str) -> str:
        return "$expand=fields($select=" + ",".join(["id", *schema.COLUMNS[entity].values()]) + ")"

    def list_items(self, entity, filters=None):
        filters = dict(filters or {})
        server = {k: v for k, v in filters.items() if k in _SERVER_FILTERABLE and v is not None}
        url = f"{self._items_path(entity)}?{self._select(entity)}&$top=999"
        if server:
            cond = " and ".join(f"fields/{schema.COLUMNS[entity][k]} eq {_odata_quote(v)}" for k, v in server.items())
            url += "&$filter=" + urllib.parse.quote(cond)
        try:
            items = self.graph.get_all(url)
        except GraphError as e:
            if not server or e.status != 400:
                raise
            # Column not indexed yet (provisioning indexes MatterNumber): fall back, as Graph suggests.
            items = self.graph.get_all(url, headers=_NON_INDEXED_OK)
        rows = [from_sp(entity, it) for it in items]
        for k, v in filters.items():
            rows = [r for r in rows if r.get(k) == v]
        return sorted(rows, key=lambda r: r["id"])

    def get_item(self, entity, item_id):
        item = self.graph.request("GET", f"{self._items_path(entity)}/{int(item_id)}?{self._select(entity)}",
                                  allow=(404,))
        if item is None:
            raise NotFound(f"{entity} {item_id}")
        return from_sp(entity, item)

    def create_item(self, entity, fields):
        item = self.graph.request("POST", self._items_path(entity), json={"fields": to_sp(entity, fields)})
        return self.get_item(entity, item["id"])

    def update_item(self, entity, item_id, fields):
        res = self.graph.request("PATCH", f"{self._items_path(entity)}/{int(item_id)}/fields",
                                 json=to_sp(entity, fields, clear_nones=True), allow=(404,))
        if res is None:
            raise NotFound(f"{entity} {item_id}")
        return self.get_item(entity, item_id)

    def delete_item(self, entity, item_id):
        res = self.graph.request("DELETE", f"{self._items_path(entity)}/{int(item_id)}", allow=(404,))
        return res

    def create_folders(self, folder_path, subfolders):
        parts = [p for p in folder_path.strip("/").split("/") if p]
        paths = []
        for i in range(len(parts)):
            paths.append((("/".join(parts[:i])), parts[i]))
        paths += [("/".join(parts), s) for s in subfolders]
        for parent, name in paths:
            where = f"root:/{_path(parent)}:" if parent else "root"
            self.graph.request("POST", f"/sites/{self.site_id}/drive/{where}/children",
                               json={"name": name, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"},
                               allow=(409,))

    def folder_url(self, folder_path):
        if not folder_path:
            return None
        try:
            item = self.graph.request("GET", f"/sites/{self.site_id}/drive/root:/{_path(folder_path)}?$select=webUrl",
                                      allow=(404,))
        except GraphError:
            return None
        return item.get("webUrl") if item else None
