"""Input validation for the five record types. Storage backends receive only cleaned dicts.

Field names follow app/storage/schema.py. Dates are "YYYY-MM-DD" strings; note times are ISO 8601 strings.
"""
import re
from datetime import date, datetime

from .storage import schema


class ValidationError(ValueError):
    def __init__(self, errors: dict):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


# field -> (type, required, extra). Types: text (one line), long (multi-line), date, datetime, number,
# bool, choice (extra = allowed values).
SPECS = {
    "matters": {
        "title": ("text", False, None),
        "number": ("matter_number", False, None),
        "client": ("text", True, None),
        "matter_type": ("choice", True, schema.MATTER_TYPES),
        "status": ("choice", False, schema.MATTER_STATUSES),
        "responsible_attorney": ("text", False, None),
        "flat_fee": ("money", False, None),
        "paid_to_date": ("money", False, None),
        "opened": ("date", False, None),
        "review_meeting": ("date", False, None),
        "signing_date": ("date", False, None),
        "closed": ("date", False, None),
        "next_step": ("text", False, None),
        "summary": ("long", False, None),
        "conflict_checked_by": ("text", False, None),
        "conflict_checked_on": ("date", False, None),
        "conflict_notes": ("long", False, None),
    },
    "people": {
        "name": ("text", True, None),
        "role": ("choice", True, schema.PERSON_ROLES),
        "relationship": ("text", False, None),
        "email": ("text", False, None),
        "phone": ("text", False, None),
        "address": ("text", False, None),
        "notes": ("long", False, None),
    },
    "tasks": {
        "title": ("text", True, None),
        "due": ("date", False, None),
        "status": ("choice", False, schema.TASK_STATUSES),
        "assigned_to": ("text", False, None),
        "notes": ("long", False, None),
        "completed": ("date", False, None),
    },
    "notes": {
        "subject": ("text", True, None),
        "when": ("datetime", False, None),
        "kind": ("choice", False, schema.NOTE_KINDS),
        "body": ("long", False, None),
        "author": ("text", False, None),
    },
    "time_entries": {
        "description": ("text", True, None),
        "date": ("date", False, None),
        "hours": ("hours", True, None),
        "rate": ("money", False, None),
        "billable": ("bool", False, None),
        "billed": ("bool", False, None),
        "timekeeper": ("text", False, None),
        "invoice_ref": ("text", False, None),
    },
}

DEFAULTS = {
    "matters": lambda: {"status": "Consult scheduled", "opened": date.today().isoformat()},
    "people": lambda: {},
    "tasks": lambda: {"status": "Not started"},
    "notes": lambda: {"kind": "Other", "when": datetime.now().astimezone().replace(microsecond=0).isoformat()},
    "time_entries": lambda: {"date": date.today().isoformat(), "rate": 0.0, "billable": True, "billed": False},
}

NUMBER_RE = re.compile(r"^\d{4}-\d{3,4}$")


def _value(kind, raw, extra):
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    if kind in ("text", "long"):
        if not isinstance(raw, str):
            raise ValueError("must be text")
        v = raw.strip()
        if kind == "text" and len(v) > 255:
            raise ValueError("must be 255 characters or fewer")
        return v
    if kind == "matter_number":
        v = str(raw).strip()
        if not NUMBER_RE.match(v):
            raise ValueError("must look like 2026-001")
        return v
    if kind == "choice":
        if raw not in extra:
            raise ValueError(f"must be one of: {', '.join(extra)}")
        return raw
    if kind == "date":
        try:
            return date.fromisoformat(str(raw)[:10]).isoformat()
        except ValueError:
            raise ValueError("must be a date like 2026-11-06") from None
    if kind == "datetime":
        try:
            v = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).replace(microsecond=0)
            if v.tzinfo is None:  # a time typed in a form: the server's local time
                v = v.astimezone()
            return v.isoformat()
        except ValueError:
            raise ValueError("must be a date and time like 2026-11-06T14:30") from None
    if kind in ("money", "hours"):
        if isinstance(raw, bool):
            raise ValueError("must be a number")
        try:
            v = round(float(raw), 2)
        except (TypeError, ValueError):
            raise ValueError("must be a number") from None
        if v < 0:
            raise ValueError("can't be negative")
        if kind == "hours" and not (0 < v <= 24):
            raise ValueError("must be more than 0 and at most 24")
        return v
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        if str(raw).lower() in ("true", "1", "yes", "on"):
            return True
        if str(raw).lower() in ("false", "0", "no", "off"):
            return False
        raise ValueError("must be yes or no")
    raise AssertionError(kind)


def clean(entity: str, data: dict, partial: bool = False) -> dict:
    """Validate input for one record. partial=True is an update: only the given fields, none required.

    Unknown fields are rejected so a typo never silently drops data.
    """
    if not isinstance(data, dict):
        raise ValidationError({"_": "expected a JSON object"})
    spec = SPECS[entity]
    errors, out = {}, {}
    for key in data:
        if key not in spec:
            errors[key] = "unknown field"
    for key, (kind, required, extra) in spec.items():
        if key not in data:
            if required and not partial:
                errors[key] = "required"
            continue
        try:
            v = _value(kind, data[key], extra)
        except ValueError as e:
            errors[key] = str(e)
            continue
        if v is None and required:
            errors[key] = "required"
            continue
        out[key] = v
    if errors:
        raise ValidationError(errors)
    if not partial:
        out = {**{k: v for k, v in DEFAULTS[entity]().items() if out.get(k) is None}, **{k: v for k, v in out.items() if v is not None}}
    return out
