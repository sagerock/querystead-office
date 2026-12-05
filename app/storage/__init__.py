"""Pick the storage backend from STORAGE_BACKEND (fake | sharepoint). Default: fake."""
import os

from .base import NotFound, Storage


def make_storage(backend: str | None = None) -> Storage:
    backend = (backend or os.getenv("STORAGE_BACKEND", "fake")).strip().lower()
    if backend == "fake":
        from .fake import FakeStorage
        return FakeStorage(seed=os.getenv("FAKE_SEED", "1") != "0")
    if backend == "sharepoint":
        from .sharepoint import SharePointStorage
        return SharePointStorage(os.getenv("SHAREPOINT_HOST"), os.getenv("SHAREPOINT_SITE_PATH"),
                                 os.getenv("SHAREPOINT_SITE_ID"))
    raise ValueError(f"unknown STORAGE_BACKEND {backend!r} (expected fake or sharepoint)")


__all__ = ["NotFound", "Storage", "make_storage"]
