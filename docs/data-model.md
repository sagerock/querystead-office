# Data model

Querystead office keeps no client records of its own. Every entity below is a **SharePoint list on the firm's
one practice site**, and documents live in that site's **Documents** library. The app reads and writes those
lists through a storage adapter (`app/storage/`). The in-memory fake backend uses the same field names, so the
Graph backend maps 1:1. The field map in code is `app/storage/schema.py`. This document and that file must
agree.

**Canonical names (2026-11-06):** the column names and choice values of the Matters, People and Matter
Tasks lists come from a working estate-planning practice's workflow, so they are the standard. Columns marked
**added** are ours; `scripts/provision_sharepoint.py` creates them (and the Matter Notes and Time Entries lists)
on any site, and never changes existing columns or choices.

Sources: a demo practice site built 2026-10-28 (Matters, People, Matter Tasks, and the client/matter folder
template) and Microsoft's archived Matter Center
(github.com/microsoft/mattercenter). From Matter Center we took the conflict-check record kept on the matter
(checked by, checked on, conflict identified) and the idea of a fixed folder set created with each matter.

## Conventions

- **The matter number is the key.** Format `YYYY-NNN` (e.g. `2026-901`). Child lists (People, Matter Tasks,
  Matter Notes, Time Entries) carry it in a plain, **indexed** text column `MatterNumber`, not a SharePoint lookup
  column. They also keep the demo's `Matter` column, holding the matter's Title ("2026-901 Henderson") for people
  reading the list in SharePoint; the app fills both and reads only `MatterNumber`. Provisioning backfilled
  `MatterNumber` on older rows from the `Matter` prefix. Plain text keeps the Graph calls simple (`$filter=fields/MatterNumber eq '2026-901'`, which needs the
  column indexed) and keeps the lists readable when the attorney opens them in SharePoint herself.
  The number can't change after the matter is created.
- **`Title` carries each row's main text**, because every SharePoint list has it and shows it first.
- **Item ids** are SharePoint's per-list integer ids. The fake backend imitates them.
- **Dates** are date-only (`YYYY-MM-DD`), stored in SharePoint as DateTime columns with "Date only" format. The
  Graph backend writes noon UTC on the date and reads back the date part, which is correct for every US time zone.
  Note timestamps are full DateTime (UTC ISO 8601).
- **Money fields are plain numbers** (SharePoint Number or Currency columns), used only to show totals and,
  later, to build a *draft* QuickBooks invoice the attorney reviews and sends. Nothing here holds, moves or
  accounts for money. Trust accounting is out of scope.
- Choice columns list their values below. The app validates against the same lists; a firm can add values
  later in `schema.py` and the SharePoint column together.

## Matters (list `Matters`)

One row per matter. Title follows the demo: `<number> <surname>`, e.g. "2026-901 Henderson" (generated when left
blank).

| App field | SharePoint column | Type | Notes |
|---|---|---|---|
| `id` | (item id) | integer | read-only |
| `title` | `Title` | Single line of text | "2026-901 Henderson" |
| `number` | `MatterNumber` | Single line of text, indexed | `YYYY-NNN`; assigned on create if blank; never changes |
| `client` | `Client` | Single line of text | Natural order, "Robert & Margaret Henderson" |
| `matter_type` | `MatterType` | Choice | Estate plan - trust, Estate plan - will, Probate, Trust administration, Guardianship, Update/amendment |
| `status` | `Status` | Choice | Consult scheduled, Engaged, Questionnaire out, Drafting, Client review, Ready to sign, Signed - funding, Closed |
| `flat_fee` | `FlatFee` | Currency | Quoted fee, informational |
| `paid_to_date` | `PaidToDate` | Currency | Informational only; LawPay becomes the source later |
| `opened` | `Opened` | Date only | Defaults to today on create |
| `review_meeting` | `ReviewMeeting` | Date only | |
| `signing_date` | `SigningDate` | Date only | |
| `next_step` | `NextStep` | Single line of text | |
| `summary` | `Summary` | Multiple lines of text (plain) | |
| `responsible_attorney` | `ResponsibleAttorney` | Single line of text | added |
| `closed` | `ClosedDate` | Date only | added; set when status becomes Closed, if blank |
| `folder_path` | `FolderPath` | Single line of text | added; path inside the Documents library, set on create (backfilled for 2026-901) |
| `conflict_checked_by` | `ConflictCheckedBy` | Single line of text | added; Matter Center idea |
| `conflict_checked_on` | `ConflictCheckedOn` | Date only | added |
| `conflict_notes` | `ConflictNotes` | Multiple lines of text (plain) | added; the attorney's own conclusion; the app never decides |

## People (list `People`)

One row per **person on a matter, in a role** (the demo's shape, rather than a separate link list): someone who is
a client on one matter and a beneficiary on another appears in two rows. Conflict search reads every row. If firms
need one record per human later, add a `Contacts` list and a `ContactId` column here.

| App field | SharePoint column | Type | Notes |
|---|---|---|---|
| `id` | (item id) | integer | |
| `name` | `Title` | Single line of text | Full name |
| `matter_number` | `MatterNumber` | Single line of text, indexed | added |
| `matter` | `Matter` | Single line of text | The matter's Title |
| `role` | `Role` | Choice | Client, Co-client / spouse, Successor trustee, Backup trustee, Executor, Successor executor, Financial POA agent, Healthcare POA agent, Beneficiary, Guardian |
| `relationship` | `Relationship` | Single line of text | "Wife of Robert", "Daughter" |
| `email` | `Email` | Single line of text | |
| `phone` | `Phone` | Single line of text | |
| `address` | `Address` | Single line of text | |
| `notes` | `Notes` | Multiple lines of text (plain) | Gaps such as "MAILING ADDRESS MISSING" go here |

## Tasks (list `Matter Tasks`)

| App field | SharePoint column | Type | Notes |
|---|---|---|---|
| `id` | (item id) | integer | |
| `title` | `Title` | Single line of text | |
| `matter_number` | `MatterNumber` | Single line of text, indexed | added |
| `matter` | `Matter` | Single line of text | The matter's Title |
| `due` | `Due` | Date only | Deadlines also become Outlook events in a later stage |
| `status` | `TaskStatus` | Choice | Not started, In progress, Waiting on client, Done |
| `notes` | `Notes` | Multiple lines of text (plain) | |
| `assigned_to` | `AssignedTo` | Single line of text | added |
| `completed` | `CompletedDate` | Date only | added; set when status becomes Done, if blank |

Overdue = `due` before today and status not Done (computed by the app, not stored).

## Notes (list `Matter Notes`, added)

| App field | SharePoint column | Type | Notes |
|---|---|---|---|
| `id` | (item id) | integer | |
| `subject` | `Title` | Single line of text | |
| `matter_number` | `MatterNumber` | Single line of text, indexed | |
| `matter` | `Matter` | Single line of text | The matter's Title |
| `when` | `NoteDate` | Date and time | Defaults to now |
| `kind` | `NoteKind` | Choice | Call, Meeting, Email, Other |
| `body` | `Body` | Multiple lines of text (plain) | |
| `author` | `NoteAuthor` | Single line of text | (`Author` is SharePoint's built-in Created By) |

## Time entries (list `Time Entries`, added)

| App field | SharePoint column | Type | Notes |
|---|---|---|---|
| `id` | (item id) | integer | |
| `description` | `Title` | Single line of text (255) | What the time was for |
| `matter_number` | `MatterNumber` | Single line of text, indexed | |
| `matter` | `Matter` | Single line of text | The matter's Title |
| `date` | `EntryDate` | Date only | Defaults to today |
| `hours` | `Hours` | Number, 2 decimals | > 0 and at most 24 |
| `rate` | `Rate` | Currency | Hourly rate; may be 0 (flat-fee matters still log time) |
| `billable` | `Billable` | Yes/No | Default Yes |
| `billed` | `Billed` | Yes/No | Default No; set when the time is on an invoice the attorney sent |
| `timekeeper` | `Timekeeper` | Single line of text | |
| `invoice_ref` | `InvoiceRef` | Single line of text | Planned: the QuickBooks draft invoice id |

Amount = hours x rate, computed by the app (not stored). Matter totals: all hours, billable hours, unbilled
billable amount, billed amount.

## Folder template (Documents library)

```
Documents/
  Clients/
    <Last, First & First>/           e.g. "Henderson, Robert & Margaret"
      <MatterNumber> <Type label>/   e.g. "2026-901 Estate Plan"
        1 Intake
        2 Drafts
        3 Signed
        4 Correspondence
        5 Funding
```

- The client folder name is derived from `Client` ("Robert & Margaret Henderson" -> "Henderson, Robert & Margaret";
  a client already written "Last, First" is kept). The type label shortens the matter type: both "Estate plan"
  types -> "Estate Plan", "Trust administration" -> "Trust Administration", "Update/amendment" -> "Amendment",
  others as written.
- The subfolder names are configurable (`MATTER_SUBFOLDERS`, comma-separated); these five are the default.
- `folder_path` is computed once, at matter creation, and stored, so renaming the client later doesn't orphan
  the folder. Characters SharePoint rejects in names (`" * : < > ? / \ |`, leading/trailing spaces and dots)
  are removed.
- The app links to folders and lists their files. It **never copies files out** of the library.
- "3 Signed" is the folder a later client-side feature in the Querystead portal may read from, and only that one.

## Not in the model on purpose

Trust ledgers, payments (LawPay, read-only, planned), invoices (QuickBooks owns them, planned), court-rule
deadline math, documents' contents.
