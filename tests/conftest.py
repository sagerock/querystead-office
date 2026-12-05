import pytest

from app import create_app
from app.auth import Auth, AuthConfig
from app.storage.fake import FakeStorage


@pytest.fixture
def store():
    return FakeStorage(seed=True)


@pytest.fixture
def client(store):
    app = create_app(storage=store, auth=Auth(AuthConfig(mode="dev")))
    app.config["TESTING"] = True
    c = app.test_client()
    c.environ_base["HTTP_X_QUERYSTEAD"] = "1"  # the CSRF header the web app sends on every call
    return c
