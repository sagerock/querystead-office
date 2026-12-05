"""The storage adapter: the only way the app touches firm records.

Backends are deliberately dumb list-item stores, so each method maps to one or two Microsoft Graph calls on a
SharePoint list (see sharepoint.py). Business rules (matter numbers, folder paths, totals, conflict search)
live in app/service.py and app/conflicts.py and work the same on every backend.

Entities: "matters", "people", "tasks", "notes", "time_entries" (schema.LISTS). Records are plain dicts keyed
by the app field names in schema.COLUMNS, plus "id" (the list item id, an int). Missing values are None.
"""
from abc import ABC, abstractmethod


class NotFound(LookupError):
    pass


class Storage(ABC):
    #: short backend name shown in /api/health
    name = "base"

    @abstractmethod
    def list_items(self, entity: str, filters: dict | None = None) -> list[dict]:
        """All items of one list, optionally filtered by exact match on app fields (e.g. matter_number).

        Ordered by id ascending.
        """

    @abstractmethod
    def get_item(self, entity: str, item_id: int) -> dict:
        """One item by id. Raises NotFound."""

    @abstractmethod
    def create_item(self, entity: str, fields: dict) -> dict:
        """Create an item from app fields; returns the stored record with its new id."""

    @abstractmethod
    def update_item(self, entity: str, item_id: int, fields: dict) -> dict:
        """Change the given fields only (None clears a field); returns the full record. Raises NotFound."""

    @abstractmethod
    def create_folders(self, folder_path: str, subfolders: list[str]) -> None:
        """Make sure Documents/<folder_path>/<each subfolder> exists. Idempotent. Never touches file contents."""

    def delete_item(self, entity: str, item_id: int) -> None:
        """Delete one item. Not used by the app (the app never deletes); tests and cleanup only."""
        raise NotImplementedError

    def folder_url(self, folder_path: str) -> str | None:
        """A browser link to the matter folder, or None when the backend has no real library."""
        return None

    def site_url(self) -> str | None:
        """The practice site's address ending in '/', for scoping Copilot search. None: no Copilot."""
        return None
