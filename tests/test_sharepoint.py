"""SharePoint backend with Graph mocked at the HTTP layer. No network."""
import json
import re

import pytest

import authkit
from app import create_app
from app.storage import NotFound, schema
from app.storage.graph import Graph, GraphError
from app.storage.sharepoint import SharePointStorage, from_sp, to_sp

SITE = "site-1"


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.content = b"" if body is None else json.dumps(body).encode()
        self.text = self.content.decode()

    def json(self):
        return self._body


class FakeGraphSite:
    """Just enough of Graph's list and drive API, in memory, keyed by SharePoint column names."""

    def __init__(self):
        self.calls = []
        self.lists = {name: f"list-{i}" for i, name in enumerate(schema.LISTS.values())}
        self.items = {lid: {} for lid in self.lists.values()}
        self.next_id = 1
        self.folders = {"Clients"}
        self.indexed = True
        self.throttle_once = False

    def request(self, method, url, json=None, headers=None, timeout=None):
        self.calls.append((method, url, json, dict(headers or {})))
        if self.throttle_once:
            self.throttle_once = False
            return Resp(429, {"error": {"code": "TooManyRequests"}}, {"Retry-After": "0"})
        path = url.replace("https://graph.microsoft.com/v1.0", "")
        if path.startswith(f"/sites/{SITE}/lists?"):
            return Resp(200, {"value": [{"id": v, "displayName": k} for k, v in self.lists.items()]})
        m = re.match(rf"/sites/{SITE}/lists/([^/]+)/items(?:/(\d+))?(/fields)?(?:\?(.*))?$", path)
        if m:
            lid, iid, fields, query = m.groups()
            store = self.items[lid]
            if method == "GET" and iid is None:
                rows = list(store.values())
                if query and "$filter" in query:
                    from urllib.parse import unquote
                    f = unquote(query.split("$filter=")[1])
                    if not self.indexed and "Prefer" not in (headers or {}):
                        return Resp(400, {"error": {"code": "invalidRequest", "message": "not indexed"}})
                    col, val = re.match(r"fields/(\w+) eq '(.*)'", f).groups()
                    rows = [r for r in rows if r["fields"].get(col) == val.replace("''", "'")]
                # page in twos to exercise nextLink
                if "skip=" in (query or ""):
                    start = int(re.findall(r"skip=(\d+)", query)[-1])
                else:
                    start = 0
                page = rows[start:start + 2]
                body = {"value": page}
                if start + 2 < len(rows):
                    body["@odata.nextLink"] = f"https://graph.microsoft.com/v1.0{path.split('?')[0]}?{re.sub(r'&skip=\d+', '', query or '')}&skip={start + 2}"
                return Resp(200, body)
            if method == "GET":
                it = store.get(int(iid))
                return Resp(200, it) if it else Resp(404, {"error": {"code": "itemNotFound"}})
            if method == "POST":
                iid = self.next_id
                self.next_id += 1
                store[iid] = {"id": str(iid), "fields": {**json["fields"], "id": str(iid)}}
                return Resp(201, store[iid])
            if method == "PATCH" and fields:
                it = store.get(int(iid))
                if not it:
                    return Resp(404, {"error": {"code": "itemNotFound"}})
                for k, v in json.items():
                    if v is None:
                        it["fields"].pop(k, None)
                    else:
                        it["fields"][k] = v
                return Resp(200, it["fields"])
            if method == "DELETE":
                store.pop(int(iid), None)
                return Resp(204)
        m = re.match(rf"/sites/{SITE}/drive/(root|root:/(.*):)/children$", path)
        if m and method == "POST":
            from urllib.parse import unquote
            parent = unquote(m.group(2) or "")
            full = f"{parent}/{json['name']}" if parent else json["name"]
            if full in self.folders:
                return Resp(409, {"error": {"code": "nameAlreadyExists"}})
            self.folders.add(full)
            return Resp(201, {"name": json["name"]})
        m = re.match(rf"/sites/{SITE}/drive/root:/(.*)\?\$select=webUrl$", path)
        if m:
            from urllib.parse import unquote
            p = unquote(m.group(1))
            if p in self.folders:
                return Resp(200, {"webUrl": f"https://contoso.sharepoint.com/sites/x/Shared%20Documents/{m.group(1)}"})
            return Resp(404, {"error": {"code": "itemNotFound"}})
        return Resp(500, {"error": {"code": "unmocked", "message": f"{method} {path}"}})


@pytest.fixture
def site():
    return FakeGraphSite()


@pytest.fixture
def sp(site):
    return SharePointStorage(site_id=SITE, graph=Graph(lambda: "tok", session=site))


def seed_henderson(sp):
    sp.create_item("matters", {"title": "2026-901 Henderson", "number": "2026-901",
                               "client": "Robert & Margaret Henderson", "matter_type": "Estate plan - trust",
                               "status": "Drafting", "opened": "2026-10-21", "flat_fee": 3500, "paid_to_date": 1750,
                               "folder_path": "Clients/Henderson, Robert & Margaret/2026-901 Estate Plan"})
    sp.create_item("tasks", {"title": "Get deed", "matter_number": "2026-901", "matter": "2026-901 Henderson",
                             "due": "2026-10-30", "status": "Waiting on client"})


# ---- pure mapping --------------------------------------------------------------------------------------

def test_to_sp_maps_names_and_types():
    out = to_sp("time_entries", {"description": "Draft", "matter_number": "2026-901", "date": "2026-11-06",
                                 "hours": "1.5", "rate": 250, "billable": 1, "billed": False, "invoice_ref": None})
    assert out == {"Title": "Draft", "MatterNumber": "2026-901", "EntryDate": "2026-11-06T12:00:00Z",
                   "Hours": 1.5, "Rate": 250.0, "Billable": True, "Billed": False}


def test_to_sp_update_sends_nulls():
    assert to_sp("tasks", {"completed": None, "status": "Done"}, clear_nones=True) == {
        "CompletedDate": None, "TaskStatus": "Done"}


def test_to_sp_datetime_to_utc():
    assert to_sp("notes", {"when": "2026-11-06T10:00:00-05:00"})["NoteDate"] == "2026-11-06T15:00:00Z"


def test_to_sp_rejects_unknown_field():
    with pytest.raises(KeyError):
        to_sp("matters", {"client_name": "x"})


def test_from_sp_trims_dates_and_fills_missing():
    rec = from_sp("matters", {"id": "7", "fields": {"Title": "2026-901 Henderson", "MatterNumber": "2026-901",
                                                     "Opened": "2026-10-21T07:00:00Z", "FlatFee": 3500,
                                                     "Client": "", "SigningDate": "2026-11-18T08:00:00Z"}})
    assert rec["id"] == 7 and rec["opened"] == "2026-10-21" and rec["signing_date"] == "2026-11-18"
    assert rec["flat_fee"] == 3500.0 and rec["client"] is None and rec["summary"] is None
    assert set(rec) == set(schema.COLUMNS["matters"]) | {"id"}


def test_every_schema_column_round_trips():
    sample = {"text": "x", "note": "a\nb", "choice": None, "date": "2026-01-02", "datetime": "2026-01-02T03:04:05Z",
              "currency": 1.25, "number": 2.5, "boolean": True}
    for entity, cols in schema.SCHEMA.items():
        rec = {c.field: (c.choices[0] if c.type == "choice" else sample[c.type]) for c in cols}
        back = from_sp(entity, {"id": "1", "fields": to_sp(entity, rec)})
        assert {k: v for k, v in back.items() if k != "id"} == rec, entity


# ---- backend against mocked Graph ----------------------------------------------------------------------

def test_crud_and_filter(sp, site):
    seed_henderson(sp)
    m = sp.list_items("matters", {"number": "2026-901"})
    assert len(m) == 1 and m[0]["client"] == "Robert & Margaret Henderson" and m[0]["opened"] == "2026-10-21"
    get_calls = [c for c in site.calls if c[0] == "GET" and "/items?" in c[1]]
    assert "fields/MatterNumber%20eq%20%272026-901%27" in get_calls[-1][1]
    t = sp.list_items("tasks", {"matter_number": "2026-901"})[0]
    u = sp.update_item("tasks", t["id"], {"status": "Done", "completed": "2026-11-06"})
    assert u["status"] == "Done" and u["completed"] == "2026-11-06"
    u = sp.update_item("tasks", t["id"], {"completed": None})
    assert u["completed"] is None
    sp.delete_item("tasks", t["id"])
    with pytest.raises(NotFound):
        sp.get_item("tasks", t["id"])
    with pytest.raises(NotFound):
        sp.update_item("tasks", 999, {"title": "x"})


def test_paging_follows_next_link(sp):
    for i in range(5):
        sp.create_item("people", {"name": f"P{i}", "matter_number": "2026-901", "role": "Beneficiary"})
    assert [p["name"] for p in sp.list_items("people")] == [f"P{i}" for i in range(5)]


def test_filter_quotes_are_escaped(sp, site):
    sp.list_items("tasks", {"matter_number": "O'Neil"})
    assert "O%27%27Neil" in site.calls[-1][1]


def test_non_indexed_fallback(sp, site):
    site.indexed = False
    seed_henderson(sp)
    assert len(sp.list_items("tasks", {"matter_number": "2026-901"})) == 1
    assert site.calls[-1][3].get("Prefer") == "HonorNonIndexedQueriesWarningMayFailRandomly"


def test_throttling_retry(sp, site):
    site.throttle_once = True
    assert sp.list_items("matters") == []


def test_errors_surface(sp, site):
    with pytest.raises(GraphError):
        sp.graph.request("GET", "/unmocked")


def test_create_folders_idempotent(sp, site):
    sp.create_folders("Clients/Patel, Anika/2026-902 Estate Plan", ["1 Intake", "3 Signed"])
    sp.create_folders("Clients/Patel, Anika/2026-902 Estate Plan", ["1 Intake", "3 Signed"])
    assert "Clients/Patel, Anika/2026-902 Estate Plan/3 Signed" in site.folders
    assert sp.folder_url("Clients/Patel, Anika/2026-902 Estate Plan").startswith("https://contoso.sharepoint.com/")
    assert sp.folder_url("Clients/Nobody") is None


def test_list_ids_cached(sp, site):
    sp.list_items("matters")
    sp.list_items("tasks")
    assert sum(1 for c in site.calls if "/lists?" in c[1]) == 1


def test_api_on_sharepoint_backend(sp, site):
    seed_henderson(sp)
    c = create_app(storage=sp, auth=authkit.entra_auth()).test_client()
    c.environ_base["HTTP_X_QUERYSTEAD"] = "1"
    assert c.get("/api/health").json["storage"] == "sharepoint"
    assert c.get("/api/matters/2026-901").status_code == 401  # real data never without sign-in
    authkit.sign_in(c)
    d = c.get("/api/matters/2026-901").json
    assert d["matter"]["title"] == "2026-901 Henderson"
    assert d["folder"]["url"] is None  # folder not in the mocked drive
    r = c.post("/api/matters/2026-901/notes", json={"subject": "Call", "body": "hi"})
    assert r.status_code == 201
    note = r.json["item"]
    assert note["author"] == "Avery Quinn"
    assert note["matter"] == "2026-901 Henderson" and note["when"].endswith("Z")
    m = c.post("/api/matters", json={"client": "Anika Patel", "matter_type": "Estate plan - will"}).json["matter"]
    assert m["title"].endswith(" Patel")
    assert f"{m['folder_path']}/5 Funding" in site.folders
    assert c.get(f"/api/matters/{m['number']}").json["folder"]["url"]
