"""Business rules on top of any storage backend: matter numbers, folder paths, task dates, time totals."""
import os
import re
from datetime import date

from . import models
from .storage import NotFound, Storage, schema

_BAD_NAME_CHARS = re.compile(r'["*:<>?/\\|]')


class Conflict(Exception):
    """A request that clashes with existing data (e.g. a matter number already in use)."""


def subfolders() -> list[str]:
    raw = os.getenv("MATTER_SUBFOLDERS", "")
    names = [_safe_name(s) for s in raw.split(",") if s.strip()]
    return names or list(schema.DEFAULT_SUBFOLDERS)


def _safe_name(name: str) -> str:
    """A folder name SharePoint accepts."""
    cleaned = _BAD_NAME_CHARS.sub("", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or "Unnamed"


# Folder labels for matter types (the demo's folder is "2026-901 Estate Plan" for "Estate plan - trust").
FOLDER_TYPE_LABELS = {
    "Estate plan - trust": "Estate Plan",
    "Estate plan - will": "Estate Plan",
    "Trust administration": "Trust Administration",
    "Update/amendment": "Amendment",
}


def client_folder_name(client: str) -> str:
    """"Robert & Margaret Henderson" -> "Henderson, Robert & Margaret" (the demo's folder style).

    Already "Last, First" stays as is. A single word stays as is. Simple on purpose: the attorney sees the
    resulting path on the matter page, and it is stored, so later edits to Client don't move the folder.
    """
    client = " ".join((client or "").split())
    if "," in client or " " not in client:
        return client
    first, _, last = client.rpartition(" ")
    return f"{last}, {first}"


def surname(client: str) -> str:
    return client_folder_name(client).split(",")[0].strip()


def default_title(number: str, client: str) -> str:
    """The demo's matter title convention: "2026-901 Henderson"."""
    return f"{number} {surname(client)}".strip()


def folder_path_for(client: str, number: str, matter_type: str) -> str:
    """Clients/<Last, First & First>/<Number> <Type label>, e.g.
    Clients/Henderson, Robert & Margaret/2026-901 Estate Plan"""
    label = FOLDER_TYPE_LABELS.get(matter_type, matter_type)
    return f"Clients/{_safe_name(client_folder_name(client))}/{_safe_name(f'{number} {label}')}"


def next_matter_number(store: Storage, year: int | None = None) -> str:
    year = year or date.today().year
    highest = 0
    for m in store.list_items("matters"):
        num = m.get("number") or ""
        if num.startswith(f"{year}-"):
            try:
                highest = max(highest, int(num.split("-", 1)[1]))
            except ValueError:
                pass
    return f"{year}-{highest + 1:03d}"


def find_matter(store: Storage, number: str) -> dict:
    rows = store.list_items("matters", {"number": number})
    if not rows:
        raise NotFound(f"matter {number}")
    return rows[0]


def _task_view(t: dict, today: str) -> dict:
    return {**t, "overdue": bool(t.get("due") and t["due"] < today and t.get("status") != "Done")}


def list_matters(store: Storage, status: str | None = None, q: str | None = None) -> list[dict]:
    """Matters for the list page. status: a matter status, "open" (anything not Closed), or None/"all".
    q: case-insensitive text match on number, title, client, next step, and names of people on the matter.
    """
    matters = store.list_items("matters")
    if status and status not in ("all", ""):
        if status == "open":
            matters = [m for m in matters if m.get("status") != "Closed"]
        else:
            matters = [m for m in matters if m.get("status") == status]
    if q and q.strip():
        needle = q.strip().lower()
        names: dict[str, list[str]] = {}
        for p in store.list_items("people"):
            names.setdefault(p.get("matter_number"), []).append(p.get("name") or "")
        def hit(m):
            hay = [m.get("number"), m.get("title"), m.get("client"), m.get("next_step"),
                   *names.get(m.get("number"), [])]
            return any(needle in (h or "").lower() for h in hay)
        matters = [m for m in matters if hit(m)]

    today = date.today().isoformat()
    tasks_by: dict[str, list[dict]] = {}
    for t in store.list_items("tasks"):
        tasks_by.setdefault(t.get("matter_number"), []).append(t)
    out = []
    for m in matters:
        open_tasks = [t for t in tasks_by.get(m["number"], []) if t.get("status") != "Done"]
        dues = sorted(t["due"] for t in open_tasks if t.get("due"))
        out.append({**m, "open_tasks": len(open_tasks),
                    "overdue_tasks": sum(1 for t in open_tasks if t.get("due") and t["due"] < today),
                    "next_due": dues[0] if dues else None})
    # Open matters first, newest number first within each group.
    open_ = sorted([m for m in out if m.get("status") != "Closed"], key=lambda m: m["number"], reverse=True)
    closed = sorted([m for m in out if m.get("status") == "Closed"], key=lambda m: m["number"], reverse=True)
    return open_ + closed


def time_totals(entries: list[dict]) -> dict:
    def amt(e):
        return round((e.get("hours") or 0) * (e.get("rate") or 0), 2)
    billable = [e for e in entries if e.get("billable")]
    return {
        "hours": round(sum(e.get("hours") or 0 for e in entries), 2),
        "billable_hours": round(sum(e.get("hours") or 0 for e in billable), 2),
        "unbilled_amount": round(sum(amt(e) for e in billable if not e.get("billed")), 2),
        "billed_amount": round(sum(amt(e) for e in billable if e.get("billed")), 2),
    }


def matter_detail(store: Storage, number: str) -> dict:
    m = find_matter(store, number)
    today = date.today().isoformat()
    people = store.list_items("people", {"matter_number": number})
    role_order = {r: i for i, r in enumerate(schema.PERSON_ROLES)}
    people.sort(key=lambda p: (role_order.get(p.get("role"), 99), p.get("name") or ""))
    tasks = [_task_view(t, today) for t in store.list_items("tasks", {"matter_number": number})]
    tasks.sort(key=lambda t: (t.get("status") == "Done", t.get("due") or "9999-12-31", t["id"]))
    notes = store.list_items("notes", {"matter_number": number})
    notes.sort(key=lambda n: n.get("when") or "", reverse=True)
    entries = store.list_items("time_entries", {"matter_number": number})
    entries = [{**e, "amount": round((e.get("hours") or 0) * (e.get("rate") or 0), 2)} for e in entries]
    entries.sort(key=lambda e: (e.get("date") or "", e["id"]), reverse=True)
    path = m.get("folder_path")
    folder = {"path": path, "subfolders": subfolders(), "url": store.folder_url(path) if path else None}
    return {"matter": m, "people": people, "tasks": tasks, "notes": notes, "time_entries": entries,
            "time_totals": time_totals(entries), "folder": folder}


def create_matter(store: Storage, data: dict) -> dict:
    fields = models.clean("matters", data)
    if fields.get("number"):
        if store.list_items("matters", {"number": fields["number"]}):
            raise Conflict(f"Matter number {fields['number']} is already in use.")
    else:
        fields["number"] = next_matter_number(store)
    if fields.get("status") == "Closed" and not fields.get("closed"):
        fields["closed"] = date.today().isoformat()
    if not fields.get("title"):
        fields["title"] = default_title(fields["number"], fields["client"])
    fields["folder_path"] = folder_path_for(fields["client"], fields["number"], fields["matter_type"])
    matter = store.create_item("matters", fields)
    store.create_folders(fields["folder_path"], subfolders())
    return matter


def update_matter(store: Storage, number: str, data: dict) -> dict:
    if "number" in data and data["number"] != number:
        raise models.ValidationError({"number": "a matter's number can't change"})
    data = {k: v for k, v in data.items() if k != "number"}
    changes = models.clean("matters", data, partial=True)
    m = find_matter(store, number)
    for req in ("title", "client", "matter_type", "status"):
        if req in changes and changes[req] is None:
            raise models.ValidationError({req: "required"})
    if changes.get("status") == "Closed" and m.get("status") != "Closed" and not (changes.get("closed") or m.get("closed")):
        changes["closed"] = date.today().isoformat()
    if changes.get("status") and changes["status"] != "Closed" and m.get("status") == "Closed" and "closed" not in changes:
        changes["closed"] = None  # reopened
    if not changes:
        return m
    return store.update_item("matters", m["id"], changes)


def add_record(store: Storage, entity: str, number: str, data: dict) -> dict:
    """Add a person, task, note or time entry to a matter."""
    assert entity in ("people", "tasks", "notes", "time_entries")
    matter = find_matter(store, number)
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if k not in ("matter_number", "matter")}
    fields = models.clean(entity, data)
    if entity == "tasks" and fields.get("status") == "Done" and not fields.get("completed"):
        fields["completed"] = date.today().isoformat()
    fields["matter_number"] = number
    fields["matter"] = matter.get("title")  # demo convention: child lists also show the matter's title
    return store.create_item(entity, fields)


def update_record(store: Storage, entity: str, number: str, item_id: int, data: dict) -> dict:
    assert entity in ("people", "tasks", "notes", "time_entries")
    item = store.get_item(entity, item_id)
    if item.get("matter_number") != number:
        raise NotFound(f"{entity} {item_id} on matter {number}")
    if isinstance(data, dict) and ("matter_number" in data or "matter" in data):
        raise models.ValidationError({"matter_number": "can't move a record to another matter"})
    changes = models.clean(entity, data, partial=True)
    for key, (_, required, _) in models.SPECS[entity].items():
        if required and key in changes and changes[key] is None:
            raise models.ValidationError({key: "required"})
    if entity == "tasks" and "status" in changes:
        if changes["status"] == "Done" and not item.get("completed") and "completed" not in changes:
            changes["completed"] = date.today().isoformat()
        elif changes["status"] != "Done" and "completed" not in changes:
            changes["completed"] = None
    if not changes:
        return item
    return store.update_item(entity, item_id, changes)
