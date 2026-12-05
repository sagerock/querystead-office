"""Live smoke test against a real practice site. Skipped unless QO_LIVE_SHAREPOINT=1.

Needs MS_TENANT_ID / MS_CLIENT_ID / MS_CLIENT_SECRET and SHAREPOINT_SITE_ID (or HOST + SITE_PATH) for a
test site with FICTIONAL data, with matter 2026-901. It adds one task, note and time entry marked
"TEST – Querystead office" and deletes exactly those items afterwards. It creates no matters or folders.
"""
import os
from datetime import date

import pytest

from app import service
from app.storage import make_storage

pytestmark = pytest.mark.skipif(os.getenv("QO_LIVE_SHAREPOINT") != "1", reason="live SharePoint test (opt-in)")

MARK = "TEST – Querystead office"
MATTER = os.getenv("QO_LIVE_MATTER", "2026-901")


def test_live_round_trip():
    store = make_storage("sharepoint")
    created = []
    try:
        matters = service.list_matters(store)
        assert any(m["number"] == MATTER for m in matters)

        d = service.matter_detail(store, MATTER)
        assert d["matter"]["number"] == MATTER
        assert d["people"] and d["tasks"]
        assert all(p["matter_number"] == MATTER for p in d["people"])
        assert d["folder"]["path"] and d["folder"]["url"], "FolderPath should resolve to a library link"

        t = service.add_record(store, "tasks", MATTER, {"title": f"{MARK}: task", "due": "2026-12-15",
                                                         "status": "Not started"})
        created.append(("tasks", t["id"]))
        assert t["due"] == "2026-12-15" and t["matter"] == d["matter"]["title"]
        t = service.update_record(store, "tasks", MATTER, t["id"], {"status": "Done"})
        assert t["completed"] == date.today().isoformat()

        n = service.add_record(store, "notes", MATTER, {"subject": f"{MARK}: note", "kind": "Call",
                                                         "body": "Automated smoke test; safe to delete."})
        created.append(("notes", n["id"]))
        assert n["when"]

        e = service.add_record(store, "time_entries", MATTER, {"description": f"{MARK}: time", "hours": 0.25,
                                                                "rate": 100, "date": "2026-11-06"})
        created.append(("time_entries", e["id"]))
        assert (e["hours"], e["rate"], e["billable"], e["billed"], e["date"]) == (0.25, 100.0, True, False, "2026-11-06")

        d2 = service.matter_detail(store, MATTER)
        assert any(x["title"] == f"{MARK}: task" for x in d2["tasks"])
        assert any(x["subject"] == f"{MARK}: note" for x in d2["notes"])
        assert d2["time_totals"]["hours"] >= 0.25
    finally:
        for entity, item_id in created:
            item = store.get_item(entity, item_id)
            label = item.get("title") or item.get("subject") or item.get("description") or ""
            assert label.startswith(MARK), f"refusing to delete {entity} {item_id}: not a test item"
            store.delete_item(entity, item_id)
