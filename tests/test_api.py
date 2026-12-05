from datetime import date


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json == {"ok": True, "storage": "fake", "ai": "none"}


def test_meta(client):
    m = client.get("/api/meta").json
    assert "Drafting" in m["matter_statuses"] and m["subfolders"][0] == "1 Intake"


def test_matter_list_and_filters(client):
    all_ = client.get("/api/matters").json["matters"]
    assert len(all_) == 4
    assert all_[-1]["status"] == "Closed"  # closed matters last
    open_ = client.get("/api/matters?status=open").json["matters"]
    assert {m["number"] for m in open_} == {"2026-901", "2026-902", "2026-903"}
    drafting = client.get("/api/matters?status=Drafting").json["matters"]
    assert [m["number"] for m in drafting] == ["2026-901"]
    assert client.get("/api/matters?status=Nope").status_code == 400


def test_matter_list_counts(client):
    h = next(m for m in client.get("/api/matters").json["matters"] if m["number"] == "2026-901")
    assert h["open_tasks"] == 9
    assert h["overdue_tasks"] == 5
    assert h["next_due"] < date.today().isoformat()


def test_search_matches_people_on_matter(client):
    r = client.get("/api/matters?q=emily").json["matters"]
    assert [m["number"] for m in r] == ["2026-901"]
    assert [m["number"] for m in client.get("/api/matters?q=2026-903").json["matters"]] == ["2026-903"]
    assert client.get("/api/matters?q=zzzz").json["matters"] == []


def test_matter_detail(client):
    d = client.get("/api/matters/2026-901").json
    assert d["matter"]["title"] == "2026-901 Henderson"
    assert [p["role"] for p in d["people"]] == ["Client", "Co-client / spouse", "Successor trustee", "Backup trustee"]
    assert d["tasks"][0]["status"] != "Done" and d["tasks"][-1]["status"] == "Done"
    assert any(t["overdue"] for t in d["tasks"])
    assert d["notes"][0]["when"] >= d["notes"][-1]["when"]
    assert d["folder"]["path"] == "Clients/Henderson, Robert & Margaret/2026-901 Estate Plan"
    assert d["folder"]["url"] is None
    assert d["time_totals"]["hours"] == 5.2


def test_time_totals(client):
    t = client.get("/api/matters/2026-903").json["time_totals"]
    assert t == {"hours": 5.2, "billable_hours": 5.2, "unbilled_amount": 660.0, "billed_amount": 900.0}


def test_unknown_matter(client):
    assert client.get("/api/matters/2026-999").status_code == 404


def test_create_matter_assigns_number_and_folders(client, store):
    r = client.post("/api/matters", json={"client": "Chidi & Ada Okafor",
                                          "matter_type": "Estate plan - will"})
    assert r.status_code == 201, r.json
    m = r.json["matter"]
    year = date.today().year
    assert m["number"].startswith(f"{year}-")
    assert m["title"] == f"{m['number']} Okafor"
    assert m["status"] == "Consult scheduled" and m["opened"] == date.today().isoformat()
    assert m["folder_path"] == f"Clients/Okafor, Chidi & Ada/{m['number']} Estate Plan"
    assert f"{m['folder_path']}/5 Funding" in store.folders
    assert client.get(f"/api/matters/{m['number']}").status_code == 200


def test_next_number_follows_highest(client):
    year = date.today().year
    client.post("/api/matters", json={"client": "A", "matter_type": "Probate",
                                      "number": f"{year}-950"})
    m = client.post("/api/matters", json={"client": "B", "matter_type": "Probate"}).json["matter"]
    assert m["number"] == f"{year}-951"


def test_folder_names_are_sharepoint_safe(client):
    m = client.post("/api/matters", json={"title": "x", "client": 'Smith: "J" / K?',
                                          "matter_type": "Update/amendment", "number": "2026-500"}).json["matter"]
    assert m["folder_path"] == "Clients/K, Smith J/2026-500 Amendment"


def test_create_matter_validation(client):
    r = client.post("/api/matters", json={"title": 5, "matter_type": "Divorce", "flat_fee": "abc", "oops": 1})
    assert r.status_code == 400
    f = r.json["fields"]
    assert set(f) == {"title", "client", "matter_type", "flat_fee", "oops"}
    assert client.post("/api/matters", data="not json", content_type="text/plain").status_code == 400


def test_duplicate_number_rejected(client):
    r = client.post("/api/matters", json={"client": "x", "matter_type": "Probate",
                                          "number": "2026-901"})
    assert r.status_code == 409


def test_update_matter(client):
    r = client.patch("/api/matters/2026-902", json={"status": "Engaged", "next_step": "Draft documents",
                                                    "flat_fee": "2400", "signing_date": "2026-12-01"})
    assert r.status_code == 200
    m = r.json["matter"]
    assert (m["status"], m["next_step"], m["flat_fee"]) == ("Engaged", "Draft documents", 2400.0)


def test_closing_and_reopening_sets_closed_date(client):
    m = client.patch("/api/matters/2026-902", json={"status": "Closed"}).json["matter"]
    assert m["closed"] == date.today().isoformat()
    m = client.patch("/api/matters/2026-902", json={"status": "Engaged"}).json["matter"]
    assert m["closed"] is None


def test_update_matter_rules(client):
    assert client.patch("/api/matters/2026-902", json={"number": "2026-777"}).status_code == 400
    assert client.patch("/api/matters/2026-902", json={"title": ""}).status_code == 400
    assert client.patch("/api/matters/2026-999", json={"title": "x"}).status_code == 404


def test_add_task_and_complete_it(client):
    r = client.post("/api/matters/2026-902/tasks", json={"title": "Send engagement letter", "due": "2026-12-01"})
    assert r.status_code == 201
    t = r.json["item"]
    assert t["matter_number"] == "2026-902" and t["matter"] == "2026-902 Patel"
    assert t["status"] == "Not started"
    done = client.patch(f"/api/matters/2026-902/tasks/{t['id']}", json={"status": "Done"}).json["item"]
    assert done["completed"] == date.today().isoformat()
    undone = client.patch(f"/api/matters/2026-902/tasks/{t['id']}", json={"status": "In progress"}).json["item"]
    assert undone["completed"] is None


def test_task_must_belong_to_matter(client):
    t = client.post("/api/matters/2026-902/tasks", json={"title": "x"}).json["item"]
    assert client.patch(f"/api/matters/2026-901/tasks/{t['id']}", json={"status": "Done"}).status_code == 404
    assert client.patch(f"/api/matters/2026-902/tasks/{t['id']}",
                        json={"matter_number": "2026-901"}).status_code == 400


def test_add_note(client):
    r = client.post("/api/matters/2026-901/notes", json={"subject": "Called Robert", "kind": "Call",
                                                         "body": "He picked his sister as alternate."})
    assert r.status_code == 201
    d = client.get("/api/matters/2026-901").json
    assert d["notes"][0]["subject"] == "Called Robert"  # newest first
    assert client.post("/api/matters/2026-901/notes", json={"kind": "Fax"}).status_code == 400


def test_add_time_entry_updates_totals(client):
    r = client.post("/api/matters/2026-902/time", json={"description": "Draft will", "hours": 1.25,
                                                        "rate": 250})
    assert r.status_code == 201
    e = r.json["item"]
    assert e["billable"] is True and e["billed"] is False and e["date"] == date.today().isoformat()
    t = client.get("/api/matters/2026-902").json["time_totals"]
    assert t["hours"] == 1.75 and t["unbilled_amount"] == 312.5


def test_time_entry_validation(client):
    for bad in ({"description": "x", "hours": 0}, {"description": "x", "hours": 25},
                {"description": "x", "hours": 1, "rate": -5}, {"hours": 1}):
        assert client.post("/api/matters/2026-902/time", json=bad).status_code == 400


def test_add_person(client):
    r = client.post("/api/matters/2026-902/people", json={"name": "Sam Patel", "role": "Beneficiary",
                                                          "matter": "spoofed"})
    assert r.status_code == 201 and r.json["item"]["matter"] == "2026-902 Patel"
    assert client.post("/api/matters/2026-902/people", json={"name": "X", "role": "Boss"}).status_code == 400


def test_records_on_unknown_matter(client):
    assert client.post("/api/matters/2026-999/tasks", json={"title": "x"}).status_code == 404
    assert client.post("/api/matters/2026-901/invoices", json={}).status_code == 404


def test_conflict_search(client):
    r = client.get("/api/conflicts?name=David Henderson").json
    assert "decide" in r["notice"]
    assert r["matches"][0]["name"] == "David Henderson" and r["matches"][0]["match"] == "exact"
    assert r["matches"][0]["role"] == "Backup trustee"
    assert r["matches"][0]["matter_number"] == "2026-901"


def test_conflict_search_finds_across_matters(client):
    names = {(m["name"], m["matter_number"]) for m in client.get("/api/conflicts?name=david").json["matches"]}
    assert ("David Henderson", "2026-901") in names and ("David Nguyen", "2026-903") in names


def test_conflict_search_typos_and_client_names(client):
    m = client.get("/api/conflicts?name=Margret Hendersen").json["matches"]
    assert any(x["name"] == "Margaret A. Henderson" and x["match"] == "similar" for x in m)
    m = client.get("/api/conflicts?name=Kowalski").json["matches"]
    assert {x["source"] for x in m} == {"People", "Matters (client name)"}


def test_conflict_search_no_match_and_short(client):
    assert client.get("/api/conflicts?name=Zebulon Quartermaine").json["matches"] == []
    assert client.get("/api/conflicts?name=a").json["matches"] == []


def test_spa_fallback_without_build(client, monkeypatch):
    r = client.get("/matters/2026-901")
    assert r.status_code in (200, 404)


def test_client_folder_names():
    from app.service import client_folder_name, default_title
    assert client_folder_name("Robert & Margaret Henderson") == "Henderson, Robert & Margaret"
    assert client_folder_name("Henderson, Robert") == "Henderson, Robert"
    assert client_folder_name("Cher") == "Cher"
    assert default_title("2026-905", "Anika Patel") == "2026-905 Patel"
