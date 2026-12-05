"""Set up (or bring up to date) a firm's practice site for Querystead office. Idempotent.

Driven by app/storage/schema.py: creates missing lists and columns, indexes MatterNumber, and backfills
MatterNumber on older rows from the "2026-901 Henderson" style Matter/Title text, plus each matter's FolderPath
from an existing Clients/<client>/<number> ... folder. It never deletes or renames anything and never changes
existing choice values (it reports differences instead).

  python scripts/provision_sharepoint.py                       # dry run (default): print the plan
  python scripts/provision_sharepoint.py --apply               # do it

Site: --site-id, or --host + --site-path (defaults from SHAREPOINT_SITE_ID / SHAREPOINT_HOST /
SHAREPOINT_SITE_PATH).

Who makes the changes. Creating lists and columns needs more than the app's everyday "write" grant:
  --auth app          the app registration (MS_TENANT_ID / MS_CLIENT_ID / MS_CLIENT_SECRET) with a
                      "manage" or "fullcontrol" Sites.Selected grant on the site
  --auth device       sign in as a site owner with a device code (--client-id of a public client app
                      registered by the firm, --tenant); nothing is saved to disk
  --auth token-file   a JSON file with access_token (and refresh_token; then --client-id and --tenant refresh it)
Row backfills use the app's own credentials (--data-auth app, the default) or the same sign-in
(--data-auth same).

--env-file PATH (repeatable) loads KEY=VALUE lines into the environment first, replacing any already set in your
shell; values are never printed.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.storage import schema  # noqa: E402
from app.storage.graph import LOGIN, ClientCredentials, Graph, GraphError  # noqa: E402
from app.storage.sharepoint import from_sp  # noqa: E402

NUMBER_PREFIX = re.compile(r"^\s*(\d{4}-\d{3,4})\b")
SCOPE = "https://graph.microsoft.com/.default offline_access"


def load_env_file(path: str) -> None:
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            # The file wins over the shell, so a variable left over from another firm can't slip in.
            os.environ[k.strip()] = v.strip().strip('"').strip("'")


# ---- auth ------------------------------------------------------------------------------------------------

class StaticToken:
    def __init__(self, token):
        self._t = token

    def __call__(self):
        return self._t


def refresh_token(client_id, tenant, refresh):
    r = requests.post(f"{LOGIN}/{tenant}/oauth2/v2.0/token", data={
        "client_id": client_id, "grant_type": "refresh_token", "refresh_token": refresh, "scope": SCOPE}, timeout=20)
    if r.status_code != 200:
        raise SystemExit(f"Token refresh failed ({r.status_code}); sign in again with --auth device")
    return r.json()["access_token"]


def device_code(client_id, tenant):
    r = requests.post(f"{LOGIN}/{tenant}/oauth2/v2.0/devicecode", data={"client_id": client_id, "scope": SCOPE},
                      timeout=20).json()
    print(r.get("message", r))
    while True:
        time.sleep(int(r.get("interval", 5)))
        t = requests.post(f"{LOGIN}/{tenant}/oauth2/v2.0/token", data={
            "client_id": client_id, "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "device_code": r["device_code"]}, timeout=20).json()
        if "access_token" in t:
            return t["access_token"]
        if t.get("error") not in ("authorization_pending", "slow_down"):
            raise SystemExit(f"Sign-in failed: {t.get('error')}")


def schema_graph(args) -> Graph:
    if args.auth == "app":
        return Graph(ClientCredentials())
    if args.auth == "device":
        if not (args.client_id and args.tenant):
            raise SystemExit("--auth device needs --client-id and --tenant")
        return Graph(StaticToken(device_code(args.client_id, args.tenant)))
    data = json.loads(Path(args.token_file).read_text())
    if data.get("refresh_token") and args.client_id and args.tenant:
        return Graph(StaticToken(refresh_token(args.client_id, args.tenant, data["refresh_token"])))
    return Graph(StaticToken(data["access_token"]))


# ---- column definitions ----------------------------------------------------------------------------------

def column_definition(col: schema.Column) -> dict:
    d = {"name": col.name, "displayName": col.name}
    t = col.type
    if t == "text":
        d["text"] = {}
    elif t == "note":
        d["text"] = {"allowMultipleLines": True, "textType": "plain", "linesForEditing": 6}
    elif t == "choice":
        d["choice"] = {"choices": list(col.choices), "displayAs": "dropDownMenu", "allowTextEntry": False}
    elif t == "date":
        d["dateTime"] = {"format": "dateOnly"}
    elif t == "datetime":
        d["dateTime"] = {"format": "dateTime"}
    elif t == "currency":
        d["currency"] = {"locale": "en-US"}
    elif t == "number":
        d["number"] = {"decimalPlaces": {2: "two", 0: "none"}.get(col.decimals, "automatic")}
    elif t == "boolean":
        d["boolean"] = {}
    else:
        raise ValueError(t)
    if col.indexed:
        d["indexed"] = True
    return d


_SP_TYPE_KEYS = {"text": "text", "note": "text", "choice": "choice", "date": "dateTime", "datetime": "dateTime",
                 "currency": "currency", "number": "number", "boolean": "boolean"}


# ---- plan ------------------------------------------------------------------------------------------------

def plan_schema(g: Graph, site: str):
    """Returns (actions, warnings). Actions are tuples executed by apply_schema."""
    actions, warnings = [], []
    lists = {L["displayName"]: L["id"] for L in g.get_all(f"/sites/{site}/lists?$select=id,displayName")}
    for entity, cols in schema.SCHEMA.items():
        name = schema.LISTS[entity]
        if name not in lists:
            actions.append(("create_list", entity, name, None))
            continue
        lid = lists[name]
        existing = {c["name"]: c for c in g.get_all(f"/sites/{site}/lists/{lid}/columns")}
        for col in cols:
            if col.name == "Title":
                continue
            have = existing.get(col.name)
            if not have:
                actions.append(("add_column", entity, name, col))
                continue
            key = _SP_TYPE_KEYS[col.type]
            if key not in have:
                warnings.append(f"{name}.{col.name}: SharePoint type differs from schema ({col.type}); left as is")
            if col.type == "choice":
                theirs = have.get("choice", {}).get("choices", [])
                missing = [c for c in col.choices if c not in theirs]
                extra = [c for c in theirs if c not in col.choices]
                if missing or extra:
                    warnings.append(f"{name}.{col.name}: choices differ (site lacks {missing}, site has extra "
                                    f"{extra}); left as is")
            if col.indexed and not have.get("indexed"):
                actions.append(("index_column", entity, name, (lid, have["id"], col.name)))
    return actions, warnings, lists


def describe(action) -> str:
    kind, entity, name, extra = action
    if kind == "create_list":
        cols = [c.name for c in schema.SCHEMA[entity] if c.name != "Title"]
        return f"create list {name!r} with columns {', '.join(cols)}"
    if kind == "add_column":
        return f"add column {name}.{extra.name} ({extra.type}{', indexed' if extra.indexed else ''})"
    if kind == "index_column":
        return f"index column {name}.{extra[2]}"
    if kind == "set_field":
        lid, item_id, field, value, label = extra
        return f"set {name} #{item_id} ({label}) {field} = {value!r}"
    return str(action)


def apply_schema(g: Graph, site: str, actions, lists):
    for kind, entity, name, extra in actions:
        if kind == "create_list":
            body = {"displayName": name, "list": {"template": "genericList"},
                    "columns": [column_definition(c) for c in schema.SCHEMA[entity] if c.name != "Title"]}
            created = g.request("POST", f"/sites/{site}/lists", json=body)
            lists[name] = created["id"]
            # Some tenants ignore "indexed" at list creation; make sure.
            for c in g.get_all(f"/sites/{site}/lists/{created['id']}/columns"):
                if c["name"] == "MatterNumber" and not c.get("indexed"):
                    g.request("PATCH", f"/sites/{site}/lists/{created['id']}/columns/{c['id']}", json={"indexed": True})
        elif kind == "add_column":
            g.request("POST", f"/sites/{site}/lists/{lists[name]}/columns", json=column_definition(extra))
        elif kind == "index_column":
            lid, cid, _ = extra
            g.request("PATCH", f"/sites/{site}/lists/{lid}/columns/{cid}", json={"indexed": True})
        print("  done:", describe((kind, entity, name, extra)))


def plan_backfill(g: Graph, site: str, lists: dict):
    actions = []
    folders = None
    for entity in schema.SCHEMA:
        name = schema.LISTS[entity]
        if name not in lists:
            continue  # brand-new list: nothing to backfill
        lid = lists[name]
        items = g.get_all(f"/sites/{site}/lists/{lid}/items?$expand=fields&$top=999")
        for it in items:
            rec = from_sp(entity, it)
            if entity == "matters":
                m = NUMBER_PREFIX.match(rec.get("title") or "")
                if not rec.get("number") and m:
                    actions.append(("set_field", entity, name, (lid, rec["id"], "MatterNumber", m.group(1), rec["title"])))
                number = rec.get("number") or (m.group(1) if m else None)
                if number and not rec.get("folder_path"):
                    if folders is None:
                        folders = matter_folders(g, site)
                    path = folders.get(number)
                    if path:
                        actions.append(("set_field", entity, name, (lid, rec["id"], "FolderPath", path, rec["title"])))
            else:
                m = NUMBER_PREFIX.match(rec.get("matter") or "")
                if not rec.get("matter_number") and m:
                    label = (rec.get("title") or rec.get("name") or rec.get("subject") or rec.get("description") or "")[:40]
                    actions.append(("set_field", entity, name, (lid, rec["id"], "MatterNumber", m.group(1), label)))
    return actions


def matter_folders(g: Graph, site: str) -> dict:
    """number -> 'Clients/<client>/<number ...>' for folders that already exist."""
    out = {}
    clients = g.request("GET", f"/sites/{site}/drive/root:/Clients:/children?$select=name,folder&$top=999",
                        allow=(404,))
    for c in (clients or {}).get("value", []):
        if "folder" not in c:
            continue
        sub = g.get_all(f"/sites/{site}/drive/root:/{urllib.parse.quote('Clients/' + c['name'])}:/children"
                        "?$select=name,folder&$top=999")
        for m in sub:
            mm = NUMBER_PREFIX.match(m["name"])
            if "folder" in m and mm:
                out.setdefault(mm.group(1), f"Clients/{c['name']}/{m['name']}")
    return out


def apply_backfill(g: Graph, site: str, actions):
    for kind, entity, name, extra in actions:
        lid, item_id, field, value, _ = extra
        g.request("PATCH", f"/sites/{site}/lists/{lid}/items/{item_id}/fields", json={field: value})
        print("  done:", describe((kind, entity, name, extra)))


def resolve_site(g: Graph, args) -> str:
    if args.site_id:
        return args.site_id
    if not (args.host and args.site_path):
        raise SystemExit("Give --site-id, or --host and --site-path")
    return g.get(f"/sites/{args.host}:/{urllib.parse.quote(args.site_path.strip('/'), safe='/')}?$select=id")["id"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="make the changes (default is a dry run)")
    ap.add_argument("--env-file", action="append", default=[])
    ap.add_argument("--site-id")
    ap.add_argument("--host")
    ap.add_argument("--site-path")
    ap.add_argument("--auth", choices=["app", "device", "token-file"], default="app")
    ap.add_argument("--data-auth", choices=["app", "same"], default="app")
    ap.add_argument("--token-file")
    ap.add_argument("--client-id")
    ap.add_argument("--tenant")
    args = ap.parse_args(argv)
    for f in args.env_file:
        load_env_file(f)
    args.site_id = args.site_id or os.getenv("SHAREPOINT_SITE_ID")
    args.host = args.host or os.getenv("SHAREPOINT_HOST")
    args.site_path = args.site_path or os.getenv("SHAREPOINT_SITE_PATH")

    sg = schema_graph(args)
    dg = sg if args.data_auth == "same" else Graph(ClientCredentials())
    site = resolve_site(dg, args)
    print(f"Site {site} ({'APPLY' if args.apply else 'dry run'})")

    actions, warnings, lists = plan_schema(dg, site)
    print("\nSchema:" if actions else "\nSchema: up to date")
    for a in actions:
        print("  -", describe(a))
    for w in warnings:
        print("  ! ", w)
    if args.apply and actions:
        try:
            apply_schema(sg, site, actions, lists)
        except GraphError as e:
            raise SystemExit(f"Stopped: {e}")

    backfill = plan_backfill(dg, site, lists)
    print("\nBackfill:" if backfill else "\nBackfill: nothing to do")
    for a in backfill:
        print("  -", describe(a))
    if args.apply and backfill:
        apply_backfill(dg, site, backfill)
    if not args.apply and (actions or backfill):
        print("\nDry run only. Re-run with --apply to make these changes.")


if __name__ == "__main__":
    main()
