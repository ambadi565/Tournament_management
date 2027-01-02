"""Shared fixtures. Every test runs on its own temporary database."""

import os
import sys
import tempfile

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tournament")
sys.path.insert(0, ROOT)
os.environ.setdefault("SECRET_KEY", "test-only")
# Importing the website sets up a database, so make sure it is never the real one.
os.environ["TOURNAMENT_DB"] = os.path.join(tempfile.mkdtemp(prefix="auction-tests-"), "import.db")

import db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Point the app at an empty database and upload folder."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init_db()
    return tmp_path


@pytest.fixture
def league():
    """Two teams and three waiting players. Returns their ids."""
    import players
    import teams

    ids = {}
    for key, name, colour in (("A", "Harbour Hawks", "#1d4ed8"), ("B", "Hilltop Royals", "#6d28d9")):
        ids[key], message = teams.create(
            name, colour, {"name": f"Captain {key}", "position": "Centre back"}, f"captain-{key}", "secret-pass"
        )
        assert ids[key], message
    ids["players"] = []
    for name, position in (("Arjun Nair", "Centre forward"), ("Vishnu Raj", "Goalkeeper"), ("Kiran Das", "Central midfielder")):
        player_id, message = players.add({"name": name, "position": position})
        assert player_id, message
        ids["players"].append(player_id)
    return ids


@pytest.fixture
def web(league):
    """The website with an auctioneer. Call it to get a client logged in as someone."""
    import auth
    from app import app

    auth.create_user("boss", "secret-pass", "admin")
    app.config["TESTING"] = True

    def client(username=None):
        browser = app.test_client()
        if username:
            reply = browser.post("/login", data={"username": username, "password": "secret-pass"})
            assert reply.status_code == 302
        return browser

    return client
