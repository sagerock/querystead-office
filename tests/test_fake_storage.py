import pytest

from app.storage import NotFound, make_storage, schema
from app.storage.fake import FakeStorage


def test_seed_has_four_fictional_matters(store):
    matters = store.list_items("matters")
    assert {m["number"] for m in matters} == {"2026-901", "2026-902", "2026-903", "2025-917"}
    henderson = store.list_items("matters", {"number": "2026-901"})[0]
    assert henderson["client"] == "Robert & Margaret Henderson"
    assert henderson["title"] == "2026-901 Henderson"
    assert henderson["folder_path"] == "Clients/Henderson, Robert & Margaret/2026-901 Estate Plan"
    assert "Clients/Henderson, Robert & Margaret/2026-901 Estate Plan/3 Signed" in store.folders


def test_seed_is_obviously_fake(store):
    for p in store.list_items("people"):
        if p["email"]:
            assert p["email"].endswith("@example.com")
        if p["phone"]:
            assert "-555-" in p["phone"]


def test_children_carry_matter_number_and_title(store):
    for entity in ("people", "tasks", "notes", "time_entries"):
        for row in store.list_items(entity):
            assert row["matter"].startswith(row["matter_number"] + " ")


def test_records_use_schema_fields_only(store):
    for entity, cols in schema.COLUMNS.items():
        for row in store.list_items(entity):
            assert set(row) == set(cols) | {"id"}


def test_create_get_update(store):
    t = store.create_item("tasks", {"matter_number": "2026-902", "title": "Call Anika"})
    assert t["id"] and t["status"] is None
    assert store.get_item("tasks", t["id"])["title"] == "Call Anika"
    u = store.update_item("tasks", t["id"], {"status": "Done"})
    assert u["status"] == "Done" and u["title"] == "Call Anika"


def test_filters_and_order(store):
    rows = store.list_items("tasks", {"matter_number": "2026-901"})
    assert rows and all(r["matter_number"] == "2026-901" for r in rows)
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)


def test_unknown_field_and_missing_item(store):
    with pytest.raises(KeyError):
        store.create_item("tasks", {"bogus": 1})
    with pytest.raises(NotFound):
        store.get_item("tasks", 9999)
    with pytest.raises(NotFound):
        store.update_item("tasks", 9999, {"title": "x"})


def test_returned_records_are_copies(store):
    row = store.list_items("matters")[0]
    row["title"] = "changed"
    assert store.get_item("matters", row["id"])["title"] != "changed"


def test_unseeded_store_is_empty():
    assert FakeStorage(seed=False).list_items("matters") == []


def test_make_storage(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "fake")
    assert make_storage().name == "fake"
    with pytest.raises(ValueError):
        make_storage("dropbox")


def test_sharepoint_backend_needs_credentials(monkeypatch):
    for k in ("MS_TENANT_ID", "MS_CLIENT_ID", "MS_CLIENT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    s = make_storage("sharepoint")
    with pytest.raises(RuntimeError):
        s.list_items("matters")
