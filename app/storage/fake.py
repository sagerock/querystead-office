"""In-memory backend with fictional seed data, for tests, demos and anyone trying the app.

Everything here is made up (example.com addresses, 555 phone numbers). Data lives in process memory and is
gone on restart, which is the point: no client data at rest.
"""
import copy
import threading
from datetime import date, timedelta

from . import schema
from .base import NotFound, Storage


class FakeStorage(Storage):
    name = "fake"

    def __init__(self, seed: bool = True):
        self._lock = threading.Lock()
        self._items = {e: {} for e in schema.LISTS}
        self._next_id = {e: 1 for e in schema.LISTS}
        self.folders: set[str] = set()
        if seed:
            load_seed(self)

    def _blank(self, entity):
        return {f: None for f in schema.COLUMNS[entity]}

    def list_items(self, entity, filters=None):
        with self._lock:
            rows = [copy.deepcopy(r) for _, r in sorted(self._items[entity].items())]
        for k, v in (filters or {}).items():
            rows = [r for r in rows if r.get(k) == v]
        return rows

    def get_item(self, entity, item_id):
        with self._lock:
            row = self._items[entity].get(int(item_id))
            if row is None:
                raise NotFound(f"{entity} {item_id}")
            return copy.deepcopy(row)

    def create_item(self, entity, fields):
        unknown = set(fields) - set(schema.COLUMNS[entity])
        if unknown:
            raise KeyError(f"unknown fields for {entity}: {sorted(unknown)}")
        with self._lock:
            item_id = self._next_id[entity]
            self._next_id[entity] += 1
            row = {**self._blank(entity), **copy.deepcopy(fields), "id": item_id}
            self._items[entity][item_id] = row
            return copy.deepcopy(row)

    def update_item(self, entity, item_id, fields):
        unknown = set(fields) - set(schema.COLUMNS[entity])
        if unknown:
            raise KeyError(f"unknown fields for {entity}: {sorted(unknown)}")
        with self._lock:
            row = self._items[entity].get(int(item_id))
            if row is None:
                raise NotFound(f"{entity} {item_id}")
            row.update(copy.deepcopy(fields))
            return copy.deepcopy(row)

    def delete_item(self, entity, item_id):
        with self._lock:
            self._items[entity].pop(int(item_id), None)

    def create_folders(self, folder_path, subfolders):
        with self._lock:
            self.folders.add(folder_path)
            for s in subfolders:
                self.folders.add(f"{folder_path}/{s}")


def _d(days: int) -> str:
    """A date relative to today, so the seed always has something overdue and something coming up."""
    return (date.today() + timedelta(days=days)).isoformat()


def load_seed(store: FakeStorage) -> None:
    """Four fictional estate-planning matters. Henderson 2026-901 matches the records the live test
    expects on a test site (same people, tasks and folder; dates shifted relative to today)."""
    from ..service import default_title, folder_path_for  # local import: service imports storage

    matters = [
        {"number": "2026-901", "client": "Robert & Margaret Henderson", "matter_type": "Estate plan - trust",
         "status": "Drafting", "responsible_attorney": "Avery Quinn", "flat_fee": 3500.0, "paid_to_date": 1750.0,
         "opened": _d(-16), "review_meeting": _d(0), "signing_date": _d(12),
         "next_step": "Finish trust + wills drafts; still need deed copy and Robert's HC POA alternate",
         "summary": "FICTIONAL DEMO. Robert (67) and Margaret (64) Henderson, married 38 years, Hudson OH. Joint "
                    "revocable trust, pour-over wills, financial and healthcare POAs for each. Goals: avoid probate, "
                    "Emily as successor trustee, David as backup, equal shares to the two children.",
         "conflict_checked_by": "Avery Quinn", "conflict_checked_on": _d(-17), "conflict_notes": "No matches. Cleared."},
        {"number": "2026-902", "client": "Anika Patel", "matter_type": "Estate plan - will",
         "status": "Questionnaire out", "responsible_attorney": "Avery Quinn", "flat_fee": 2200.0,
         "paid_to_date": 0.0, "opened": _d(-5), "next_step": "Get the intake questionnaire back",
         "summary": "FICTIONAL DEMO. Single parent, one minor child. Will with guardian nomination, trust for the "
                    "child, powers of attorney."},
        {"number": "2026-903", "client": "Linh Nguyen", "matter_type": "Trust administration",
         "status": "Engaged", "responsible_attorney": "Avery Quinn", "flat_fee": 4800.0, "paid_to_date": 4800.0,
         "opened": _d(-95), "next_step": "Confirm brokerage account retitled to the trust",
         "summary": "FICTIONAL DEMO. Linh Nguyen is successor trustee of the Thomas Nguyen Revocable Trust after "
                    "her father's death. Inventory done; retitling and beneficiary notices in progress.",
         "conflict_checked_by": "Avery Quinn", "conflict_checked_on": _d(-96),
         "conflict_notes": "Brother David Nguyen is a beneficiary, not a client. Disclosed in engagement letter."},
        {"number": "2025-917", "client": "Jan Kowalski", "matter_type": "Probate", "status": "Closed",
         "responsible_attorney": "Avery Quinn", "flat_fee": 6000.0, "paid_to_date": 6000.0, "opened": _d(-400),
         "closed": _d(-30), "summary": "FICTIONAL DEMO. Estate of Helen Kowalski; Jan is executor. Final account "
                                       "approved; estate closed."},
    ]
    titles = {}
    for m in matters:
        m["title"] = default_title(m["number"], m["client"])
        m["folder_path"] = folder_path_for(m["client"], m["number"], m["matter_type"])
        titles[m["number"]] = m["title"]
        store.create_item("matters", m)
        store.create_folders(m["folder_path"], schema.DEFAULT_SUBFOLDERS)

    def child(entity, num, fields):
        store.create_item(entity, {"matter_number": num, "matter": titles[num],
                                   **{k: (v if v != "" else None) for k, v in fields.items()}})

    people = [
        ("2026-901", "Robert J. Henderson", "Client", "Client", "robert.henderson@example.com", "330-555-0142",
         "1420 Maple Ridge Dr, Hudson, OH 44236", "Retired engineer. Prefers phone calls in the morning."),
        ("2026-901", "Margaret A. Henderson", "Co-client / spouse", "Wife of Robert", "margaret.henderson@example.com",
         "330-555-0143", "1420 Maple Ridge Dr, Hudson, OH 44236",
         "Executor and first-named agent on Robert's documents (and he on hers)."),
        ("2026-901", "Emily Henderson Carter", "Successor trustee", "Daughter", "emily.carter@example.com",
         "330-555-0147", "", "MAILING ADDRESS MISSING - needed for the trust. Also successor executor on both wills."),
        ("2026-901", "David Henderson", "Backup trustee", "Son", "david.henderson@example.com", "",
         "Columbus, OH (street address not given)",
         "PHONE NUMBER MISSING. Robert is undecided whether David or Emily is his healthcare POA alternate."),
        ("2026-902", "Anika Patel", "Client", "Client", "anika.patel@example.com", "614-555-0131",
         "77 Linden Ct, Columbus, OH 43215", ""),
        ("2026-902", "Rohan Patel", "Beneficiary", "Son, age 9", "", "", "", "Minor."),
        ("2026-902", "Priya Shah", "Guardian", "Anika's sister; proposed guardian", "priya.shah@example.com",
         "614-555-0132", "", ""),
        ("2026-903", "Linh Nguyen", "Successor trustee", "Daughter of the late Thomas Nguyen",
         "linh.nguyen@example.com", "419-555-0101", "12 Harbor View, Toledo, OH 43604", ""),
        ("2026-903", "David Nguyen", "Beneficiary", "Son of the late Thomas Nguyen", "dnguyen@example.com",
         "419-555-0102", "", ""),
        ("2025-917", "Jan Kowalski", "Executor", "Son of the late Helen Kowalski", "jan.kowalski@example.com",
         "216-555-0181", "", ""),
        ("2025-917", "Marta Kowalski-Reyes", "Beneficiary", "Daughter of the late Helen Kowalski",
         "marta.kr@example.com", "216-555-0182", "", ""),
    ]
    for num, name, role, rel, email, phone, addr, notes in people:
        child("people", num, {"name": name, "role": role, "relationship": rel, "email": email, "phone": phone,
                              "address": addr, "notes": notes})

    tasks = [
        ("2026-901", "Initial consultation", -16, "Done", "Fee agreement signed; $1,750 deposit paid."),
        ("2026-901", "Send client questionnaire", -15, "Done", "Sent through the portal."),
        ("2026-901", "Review completed questionnaire", -10, "Done",
         "Gaps: Emily's address, David's phone, HC POA alternate."),
        ("2026-901", "Get copy of current deed (1420 Maple Ridge Dr)", -7, "Waiting on client",
         "Asked Robert. Needed to prepare the trust deed."),
        ("2026-901", "Draft joint revocable trust", -6, "In progress", ""),
        ("2026-901", "Draft pour-over wills (Robert, Margaret)", -6, "In progress",
         "Robert's first draft generated from the basic will template; Margaret's not yet."),
        ("2026-901", "Draft financial + healthcare POAs (both)", -3, "Not started", ""),
        ("2026-901", "Confirm Robert's healthcare POA alternate (Emily or David)", -2, "Waiting on client", ""),
        ("2026-901", "Client review meeting", 0, "Not started", "10:00 AM, office."),
        ("2026-901", "Signing ceremony", 12, "Not started",
         "2:00 PM. Need two witnesses + notary. Collect $1,750 balance."),
        ("2026-901", "Fund the trust: record deed to trustees", 26, "Not started", "After signing."),
        ("2026-901", "Fund the trust: update 401(k)/IRA beneficiary forms", 26, "Not started",
         "Fidelity and Vanguard forms; trust as contingent beneficiary per plan."),
        ("2026-902", "Send intake questionnaire", -4, "Done", ""),
        ("2026-902", "Run conflict check", -2, "Not started", ""),
        ("2026-902", "Engagement letter", 3, "Not started", ""),
        ("2026-903", "Obtain EIN for the trust", -60, "Done", ""),
        ("2026-903", "Retitle brokerage account", -1, "In progress", ""),
        ("2026-903", "Mail beneficiary notices", 7, "Not started", ""),
        ("2025-917", "File final account", -45, "Done", ""),
    ]
    for num, title, due, status, notes in tasks:
        child("tasks", num, {"title": title, "due": _d(due), "status": status, "notes": notes,
                             "assigned_to": "Avery Quinn", "completed": _d(due) if status == "Done" else None})

    notes = [
        ("2026-901", "Consultation", -16, "Meeting",
         "Met with Robert and Margaret. Joint revocable trust; Emily as successor trustee, David as backup. Home "
         "on Maple Ridge to go into the trust. Robert unsure who to name as healthcare POA alternate."),
        ("2026-901", "Call with Margaret", -5, "Call",
         "She will look for the deed this weekend. Asked whether the cabin should go in the trust; told her we'd "
         "discuss at the review meeting."),
        ("2026-902", "Intake call", -5, "Call", "Anika wants her sister Priya as guardian. Child is 9."),
        ("2026-903", "Brokerage called", -3, "Call",
         "Needs certificate of trust and death certificate. Linh is sending both."),
    ]
    for num, subject, days, kind, body in notes:
        child("notes", num, {"subject": subject, "when": f"{_d(days)}T10:00:00", "kind": kind, "body": body,
                             "author": "Avery Quinn"})

    time_entries = [
        ("2026-901", "Initial consultation", -16, 1.5, 0.0, True, False),
        ("2026-901", "Review questionnaire; plan design", -10, 1.2, 0.0, True, False),
        ("2026-901", "Draft trust (in progress)", -2, 2.5, 0.0, True, False),
        ("2026-902", "Intake call", -5, 0.5, 0.0, False, False),
        ("2026-903", "Inventory and asset review", -80, 3.0, 300.0, True, True),
        ("2026-903", "Calls with brokerage and Linh", -3, 0.8, 300.0, True, False),
        ("2026-903", "Draft beneficiary notices", -1, 1.4, 300.0, True, False),
        ("2025-917", "Prepare final account", -50, 4.0, 300.0, True, True),
    ]
    for num, desc, days, hours, rate, billable, billed in time_entries:
        child("time_entries", num, {"description": desc, "date": _d(days), "hours": hours, "rate": rate,
                                    "billable": billable, "billed": billed, "timekeeper": "Avery Quinn"})
