"""Development server: python -m app  (binds 127.0.0.1 only)."""
import os

from . import create_app

if __name__ == "__main__":
    # Local development with fictional data gets the labeled sign-in bypass unless AUTH_MODE says otherwise.
    if os.getenv("STORAGE_BACKEND", "fake").strip().lower() == "fake":
        os.environ.setdefault("AUTH_MODE", "dev")
    create_app().run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5070")), debug=True)
