import shutil
from datetime import datetime, timedelta

import pytest

from parking import create_app, db

NOON = datetime(2026, 3, 11, 12, 0)  # a Wednesday


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    """Generate the demo data once; every test works on its own copy."""
    path = tmp_path_factory.mktemp("db") / "seeded.db"
    with pytest.MonkeyPatch.context() as patch:
        freeze(patch, NOON)
        create_app({"DATABASE": path})
    return path


def freeze(patch, moment):
    for module in ("parking.db.now", "parking.service.clock", "parking.assistant.clock", "parking.seed.clock"):
        patch.setattr(module, lambda: moment)


@pytest.fixture
def at(monkeypatch):
    """at(minutes) moves the clock to that many minutes after noon."""
    def move(minutes=0):
        freeze(monkeypatch, NOON + timedelta(minutes=minutes))
    move()
    return move


@pytest.fixture
def client(seeded, tmp_path, at):
    path = tmp_path / "test.db"
    shutil.copy(seeded, path)
    app = create_app({"DATABASE": path, "TESTING": True})
    client = app.test_client()
    client.set_cookie("lang", "en")
    return client


@pytest.fixture
def con(client):
    connection = db.connect(client.application.config["DATABASE"])
    yield connection
    connection.close()


def moment(minutes=0):
    return db.text(NOON + timedelta(minutes=minutes))
