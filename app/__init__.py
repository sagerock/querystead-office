"""Querystead office: Flask app factory."""
import logging
import os
from pathlib import Path

from flask import Flask, send_from_directory

from .storage import Storage, make_storage

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


def create_app(storage: Storage | None = None, auth=None) -> Flask:
    """auth: an app.auth.Auth (tests); default reads AUTH_* from the environment and refuses bad config."""
    app = Flask(__name__, static_folder=None)
    qlog = logging.getLogger("querystead")
    if not qlog.handlers:  # our diagnostics (never questions, extracts or answers) go to stderr
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
        qlog.addHandler(h)
        qlog.setLevel(logging.INFO)
    app.config["STORAGE"] = storage or make_storage()
    app.json.sort_keys = False

    from . import auth as auth_mod
    store = app.config["STORAGE"]
    auth_mod.init_app(app, store.name, auth, getattr(store, "tenant_id", None))

    from .api import bp
    app.register_blueprint(bp)

    dist = Path(os.getenv("WEB_DIST", WEB_DIST))

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def spa(path):
        """Serve the built React app (web/dist). In development, Vite serves it instead."""
        if not dist.is_dir():
            return ("Frontend not built. Run `npm run build` in web/, or use the Vite dev server.", 404)
        target = dist / path
        if path and target.is_file() and dist in target.resolve().parents:
            return send_from_directory(dist, path)
        return send_from_directory(dist, "index.html")

    return app
