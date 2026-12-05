"""JSON API under /api. Every route except /api/health needs a signed-in user (app/auth.py)."""
from flask import Blueprint, current_app, g, jsonify, request

from . import ai, auth, conflicts, copilot, models, service
from .storage import NotFound, schema

bp = Blueprint("api", __name__, url_prefix="/api")
bp.before_request(auth.require_user)

LIMITER = copilot.RateLimiter()

ENTITY_PATHS = {"people": "people", "tasks": "tasks", "notes": "notes", "time": "time_entries"}


def store():
    return current_app.config["STORAGE"]


def signed_in_name() -> str:
    return g.user.get("name") or g.user.get("username") or ""


def body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise models.ValidationError({"_": "expected a JSON object"})
    return data


@bp.errorhandler(models.ValidationError)
def _invalid(e):
    return jsonify(error="Please fix the highlighted fields.", fields=e.errors), 400


@bp.errorhandler(NotFound)
def _missing(e):
    return jsonify(error=f"Not found: {e}"), 404


@bp.errorhandler(service.Conflict)
def _clash(e):
    return jsonify(error=str(e)), 409


@bp.errorhandler(NotImplementedError)
def _not_built(e):
    return jsonify(error=f"Not available yet: {e}"), 501


@bp.get("/health")
def health():
    return jsonify(ok=True, storage=store().name, ai=ai.provider())


@bp.get("/me")
def me():
    return jsonify(user=auth.public_user(g.user))


@bp.get("/meta")
def meta():
    """Choice lists for forms, so the UI never hard-codes them."""
    return jsonify(matter_types=schema.MATTER_TYPES, matter_statuses=schema.MATTER_STATUSES,
                   person_roles=schema.PERSON_ROLES, task_statuses=schema.TASK_STATUSES,
                   note_kinds=schema.NOTE_KINDS, subfolders=service.subfolders(), storage=store().name,
                   copilot=copilot_available())


def copilot_available() -> bool:
    return bool(current_app.extensions["qo_auth"].cfg.graph_scopes) and store().name == "sharepoint"


@bp.get("/matters")
def list_matters():
    status = request.args.get("status") or None
    if status and status not in ("all", "open") and status not in schema.MATTER_STATUSES:
        raise models.ValidationError({"status": "unknown status"})
    return jsonify(matters=service.list_matters(store(), status, request.args.get("q")))


@bp.post("/matters")
def create_matter():
    data = body()
    data["conflict_checked_by"] = signed_in_name() if data.get("conflict_checked_on") else None
    return jsonify(matter=service.create_matter(store(), data)), 201


@bp.get("/matters/<number>")
def get_matter(number):
    return jsonify(service.matter_detail(store(), number))


@bp.patch("/matters/<number>")
def update_matter(number):
    data = body()
    # The checker is never typed in: it's whoever records (or changes) the check date. Other edits keep it.
    data.pop("conflict_checked_by", None)
    if "conflict_checked_on" in data:
        before = service.find_matter(store(), number).get("conflict_checked_on")
        if (data["conflict_checked_on"] or None) != before:
            data["conflict_checked_by"] = signed_in_name() if data["conflict_checked_on"] else None
    return jsonify(matter=service.update_matter(store(), number, data))


@bp.post("/matters/<number>/<kind>")
def add_record(number, kind):
    entity = ENTITY_PATHS.get(kind)
    if not entity:
        raise NotFound(kind)
    data = body()
    if entity == "notes":
        data["author"] = signed_in_name()  # always the person signed in
    elif entity == "time_entries" and not data.get("timekeeper"):
        data["timekeeper"] = signed_in_name()  # default; staff may log time for the attorney
    return jsonify(item=service.add_record(store(), entity, number, data)), 201


@bp.patch("/matters/<number>/<kind>/<int:item_id>")
def update_record(number, kind, item_id):
    entity = ENTITY_PATHS.get(kind)
    if not entity:
        raise NotFound(kind)
    data = body()
    if entity == "notes":
        # Until notes store the author's Entra object id, a display name can't prove who wrote one.
        return jsonify(error="Notes can't be edited yet. Add a new note instead."), 403
    return jsonify(item=service.update_record(store(), entity, number, item_id, data))


@bp.get("/conflicts")
def conflict_search():
    return jsonify(conflicts.search(store(), request.args.get("name", "")))


@bp.post("/copilot")
def ask_copilot():
    """Ask the practice site. Body: {"question": "...", "matter": "2026-901" (optional)}."""
    if not copilot_available():
        return jsonify(error="Copilot search needs Microsoft sign-in with Graph access and the SharePoint backend."), 501
    data = body()
    if not LIMITER.allow(g.user.get("oid", "")):
        return jsonify(error="That's a lot of questions this hour. Please wait a bit."), 429
    matter = service.find_matter(store(), data["matter"]) if data.get("matter") else None
    try:
        token = current_app.extensions["qo_auth"].graph_token(g.sid)
        site = store().site_url()
        result = copilot.ask(token, data.get("question"), site, matter)
    except auth.NeedsSignIn:
        return jsonify(error="Please sign in again to use Copilot search.", login="/auth/login"), 401
    except copilot.CopilotError as e:
        return jsonify(error=str(e)), e.status
    return jsonify(result)
