"""Logins for the auction manager and the team captains."""

import getpass
import hashlib
import ipaddress
import sqlite3
import threading
import time
from typing import Any, Optional

from werkzeug.security import check_password_hash, generate_password_hash

import db

# [Concept: Basic I/O, variables, constants, scope] Global variable for the command-line login
current_user: dict[str, Optional[str]] = {"name": None, "role": None}

ROLES: tuple[str, ...] = ("admin", "captain")
MIN_PASSWORD: int = 6


def account_error(username: str, password: str) -> str:
    """Return what is wrong with a new username or password, or an empty string."""
    # [Concept: Control] if/elif/else validation
    if not username.strip():
        return "Enter a username."
    elif len(username.strip()) > 40:
        return "The username is too long."
    elif len(password) < MIN_PASSWORD:
        return f"The password needs at least {MIN_PASSWORD} characters."
    else:
        return ""


def insert_user(cur: sqlite3.Cursor, username: str, password: str, role: str, team_id: Optional[int]) -> None:
    """Store a login inside a transaction that is already open."""
    # [Concept: SQLite] Parameterized INSERT query; only a hash of the password is kept
    cur.execute(
        "INSERT INTO users (username, password_hash, role, team_id) VALUES (?, ?, ?, ?);",
        (username.strip(), generate_password_hash(password), role, team_id),
    )


def create_user(username: str, password: str, role: str, team_id: Optional[int] = None) -> bool:
    """Create a login. Returns False if anything about it is not allowed."""
    if role not in ROLES or account_error(username, password):
        return False
    try:
        with db.transaction() as cur:
            insert_user(cur, username, password, role, team_id)
        return True
    except sqlite3.IntegrityError:
        return False


def get_user(username: str) -> Optional[dict[str, Any]]:
    """Look up a login by username, without its password."""
    # [Concept: SQLite] Parameterized SELECT query avoiding SQL injection
    rows = db.query("SELECT username, role, team_id FROM users WHERE username = ?;", (username.strip(),))
    return rows[0] if rows else None


def session_mark(username: str) -> str:
    """Return a code that changes with the password, so a new password logs out old devices."""
    rows = db.query("SELECT password_hash FROM users WHERE username = ?;", (username,))
    return hashlib.sha256(rows[0]["password_hash"].encode()).hexdigest()[:20] if rows else ""


def check_login(username: str, password: str) -> Optional[dict[str, Any]]:
    """Return the user when the password is right, otherwise None."""
    rows = db.query("SELECT password_hash FROM users WHERE username = ?;", (username.strip(),))
    if rows and check_password_hash(rows[0]["password_hash"], password):
        return get_user(username)
    return None


def set_password(username: str, password: str) -> bool:
    """Give an existing login a new password."""
    if account_error(username, password):
        return False
    with db.transaction() as cur:
        cur.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?;",
            (generate_password_hash(password), username.strip()),
        )
        return cur.rowcount == 1


# --- Slowing down people who guess passwords ---

MAX_FAILURES: int = 5
WAIT_AFTER_FAILURES: float = 60.0  # seconds

_attempts: dict[tuple[str, str], list[float]] = {}
_attempts_lock = threading.Lock()


def _visitor(ip: Optional[str], username: str) -> tuple[str, str]:
    """Identify a visitor and the login they are trying.

    Counting both together means a stranger can't lock a captain out: the
    captain's own phone has a different address.
    """
    try:
        address = ipaddress.ip_address(ip or "")
        if address.version == 6:  # one home has countless IPv6 addresses, all in the same /64 network
            address = ipaddress.ip_network(f"{address}/64", strict=False)
    except ValueError:
        address = "unknown"
    return str(address), username.strip().lower()[:80]


def may_try(ip: Optional[str], username: str) -> bool:
    """Count one login attempt. False means there were too many in the last minute."""
    key, now = _visitor(ip, username), time.monotonic()
    with _attempts_lock:
        for old in [k for k, times in _attempts.items() if now - times[-1] >= WAIT_AFTER_FAILURES]:
            del _attempts[old]
        recent = [t for t in _attempts.get(key, []) if now - t < WAIT_AFTER_FAILURES]
        if len(recent) >= MAX_FAILURES:
            return False
        _attempts[key] = [*recent, now]
    return True


def login_worked(ip: Optional[str], username: str) -> None:
    """Forget earlier mistakes after a correct password."""
    with _attempts_lock:
        _attempts.pop(_visitor(ip, username), None)


def forget_attempts() -> None:
    """Forget every attempt."""
    with _attempts_lock:
        _attempts.clear()


def has_admin() -> bool:
    """Tell whether the manager's login exists yet."""
    return bool(db.query("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1;"))


def login() -> None:
    """Log in to the command-line app."""
    # [Concept: Basic I/O, variables, constants, scope] CLI input/output and a global variable
    global current_user
    print("\n--- Log in ---")
    username = input("Username: ").strip()
    password = getpass.getpass("Password: ")
    user = check_login(username, password)
    if user is not None:
        current_user = {"name": user["username"], "role": user["role"]}
        print(f"Welcome, {user['username']}.")
    else:
        print("Wrong username or password.")
