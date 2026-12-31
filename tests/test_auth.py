import sqlite3

import pytest

import auth
import db
import settings


def test_password_is_not_stored_as_typed():
    assert auth.create_user("boss", "correct-horse", "admin")
    conn = db.get_conn()
    stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
    conn.close()
    assert "correct-horse" not in stored


def test_login():
    auth.create_user("Boss", "correct-horse", "admin")
    assert auth.check_login("boss", "correct-horse") == {"username": "Boss", "role": "admin", "team_id": None}
    assert auth.check_login("boss", "wrong") is None
    assert auth.check_login("nobody", "correct-horse") is None


def test_bad_accounts_are_refused():
    assert not auth.create_user("x", "correct-horse", "owner")
    assert not auth.create_user("x", "123", "admin")
    assert not auth.create_user(" ", "correct-horse", "admin")
    assert auth.create_user("boss", "correct-horse", "admin")
    assert not auth.create_user("BOSS", "correct-horse", "admin")


def test_set_password():
    auth.create_user("boss", "correct-horse", "admin")
    assert auth.set_password("boss", "new-password")
    assert auth.check_login("boss", "new-password")
    assert not auth.check_login("boss", "correct-horse")
    assert not auth.set_password("nobody", "new-password")


def test_default_settings():
    s = settings.get()
    assert (s["purse"], s["base_price"], s["min_squad"], s["max_squad"]) == (10000, 200, 8, 15)
    assert (s["first_seconds"], s["bid_seconds"]) == (30, 15)


@pytest.mark.parametrize(
    "values",
    [
        {"min_squad": 12, "max_squad": 8},
        {"purse": "lots"},
        {"purse": 1000, "min_squad": 8, "base_price": 200},
        {"bid_seconds": 0},
        {"name": "  "},
        {"event_date": "tomorrow"},
    ],
)
def test_bad_settings_are_refused(values):
    before = settings.get()
    assert settings.save(values)
    assert settings.get() == before


def test_transaction_rolls_back():
    with pytest.raises(RuntimeError):
        with db.transaction() as cur:
            cur.execute("INSERT INTO teams (name, colour, purse) VALUES ('X', '#000000', 5)")
            raise RuntimeError
    conn = db.get_conn()
    assert conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0] == 0
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO teams (name, colour, purse) VALUES ('X', '#000000', -5)")
    conn.close()
