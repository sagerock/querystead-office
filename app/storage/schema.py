"""The firm's SharePoint lists, column by column. Single source of truth for:

- the field map between app records and SharePoint columns (both backends),
- validation choices (app/models.py),
- provisioning a site (scripts/provision_sharepoint.py creates whatever is missing).

Must agree with docs/data-model.md. Column names and choice values for Matters, People and Matter Tasks are
taken from a working estate-planning practice's workflow (2026-11-06). Columns marked
added=True are ours, added by provisioning.

Column types: text (single line), note (multi-line plain), choice, date (date only), datetime (date and time),
currency, number, boolean.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    field: str          # app field name
    name: str           # SharePoint internal (and display) name
    type: str
    choices: tuple = ()
    indexed: bool = False
    added: bool = False  # not on the original demo lists; provisioning adds it
    decimals: int | None = None


MATTER_TYPES = ["Estate plan - trust", "Estate plan - will", "Probate", "Trust administration", "Guardianship",
                "Update/amendment"]
MATTER_STATUSES = ["Consult scheduled", "Engaged", "Questionnaire out", "Drafting", "Client review",
                   "Ready to sign", "Signed - funding", "Closed"]
OPEN_STATUSES = [s for s in MATTER_STATUSES if s != "Closed"]
PERSON_ROLES = ["Client", "Co-client / spouse", "Successor trustee", "Backup trustee", "Executor",
                "Successor executor", "Financial POA agent", "Healthcare POA agent", "Beneficiary", "Guardian"]
TASK_STATUSES = ["Not started", "In progress", "Waiting on client", "Done"]
NOTE_KINDS = ["Call", "Meeting", "Email", "Other"]

DEFAULT_SUBFOLDERS = ["1 Intake", "2 Drafts", "3 Signed", "4 Correspondence", "5 Funding"]

LISTS = {
    "matters": "Matters",
    "people": "People",
    "tasks": "Matter Tasks",
    "notes": "Matter Notes",
    "time_entries": "Time Entries",
}

# Lists provisioning may create from scratch (the first three exist on the demo site).
ADDED_LISTS = {"notes", "time_entries"}

_MATTER_LINK = [
    Column("matter_number", "MatterNumber", "text", indexed=True, added=True),
    Column("matter", "Matter", "text"),  # the matter's Title, e.g. "2026-901 Henderson" (demo convention)
]

SCHEMA: dict[str, list[Column]] = {
    "matters": [
        Column("title", "Title", "text"),
        Column("number", "MatterNumber", "text", indexed=True),
        Column("client", "Client", "text"),
        Column("matter_type", "MatterType", "choice", tuple(MATTER_TYPES)),
        Column("status", "Status", "choice", tuple(MATTER_STATUSES)),
        Column("flat_fee", "FlatFee", "currency"),
        Column("paid_to_date", "PaidToDate", "currency"),
        Column("opened", "Opened", "date"),
        Column("review_meeting", "ReviewMeeting", "date"),
        Column("signing_date", "SigningDate", "date"),
        Column("next_step", "NextStep", "text"),
        Column("summary", "Summary", "note"),
        Column("responsible_attorney", "ResponsibleAttorney", "text", added=True),
        Column("closed", "ClosedDate", "date", added=True),
        Column("folder_path", "FolderPath", "text", added=True),
        Column("conflict_checked_by", "ConflictCheckedBy", "text", added=True),
        Column("conflict_checked_on", "ConflictCheckedOn", "date", added=True),
        Column("conflict_notes", "ConflictNotes", "note", added=True),
    ],
    "people": [
        Column("name", "Title", "text"),
        *_MATTER_LINK,
        Column("role", "Role", "choice", tuple(PERSON_ROLES)),
        Column("relationship", "Relationship", "text"),
        Column("email", "Email", "text"),
        Column("phone", "Phone", "text"),
        Column("address", "Address", "text"),
        Column("notes", "Notes", "note"),
    ],
    "tasks": [
        Column("title", "Title", "text"),
        *_MATTER_LINK,
        Column("due", "Due", "date"),
        Column("status", "TaskStatus", "choice", tuple(TASK_STATUSES)),
        Column("notes", "Notes", "note"),
        Column("assigned_to", "AssignedTo", "text", added=True),
        Column("completed", "CompletedDate", "date", added=True),
    ],
    "notes": [
        Column("subject", "Title", "text"),
        *_MATTER_LINK,
        Column("when", "NoteDate", "datetime", added=True),
        Column("kind", "NoteKind", "choice", tuple(NOTE_KINDS), added=True),
        Column("body", "Body", "note", added=True),
        Column("author", "NoteAuthor", "text", added=True),
    ],
    "time_entries": [
        Column("description", "Title", "text"),
        *_MATTER_LINK,
        Column("date", "EntryDate", "date", added=True),
        Column("hours", "Hours", "number", added=True, decimals=2),
        Column("rate", "Rate", "currency", added=True),
        Column("billable", "Billable", "boolean", added=True),
        Column("billed", "Billed", "boolean", added=True),
        Column("timekeeper", "Timekeeper", "text", added=True),
        Column("invoice_ref", "InvoiceRef", "text", added=True),
    ],
}

# app field -> SharePoint column name ("id" is the list item id, not a column).
COLUMNS = {entity: {c.field: c.name for c in cols} for entity, cols in SCHEMA.items()}
TYPES = {entity: {c.field: c.type for c in cols} for entity, cols in SCHEMA.items()}
