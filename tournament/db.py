"""Database connection, schema and change signal for the football auction."""

# [Concept: Modules] sqlite3 module for relational database management
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Iterator, Optional

DB_PATH: str = os.environ.get("TOURNAMENT_DB") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "tournament.db"
)
# Uploads, exports and the secret key live beside the database.
DATA_DIR: str = os.path.dirname(os.path.abspath(DB_PATH))

# Playing positions in the order they are listed, each with its short code.
POSITIONS: dict[str, str] = {
    "Goalkeeper": "GK",
    "Right back": "RB",
    "Centre back": "CB",
    "Left back": "LB",
    "Defensive midfielder": "CDM",
    "Central midfielder": "CM",
    "Attacking midfielder": "CAM",
    "Right winger": "RW",
    "Left winger": "LW",
    "Centre forward": "CF",
}

# The auction goes group by group. Six play: each group's name, code, places in the six, and positions.
GROUPS: list[tuple[str, str, int, tuple[str, ...]]] = [
    ("Goalkeeper", "GK", 1, ("Goalkeeper",)),
    ("Defender", "DEF", 2, ("Right back", "Centre back", "Left back")),
    ("Midfielder", "MID", 2, ("Defensive midfielder", "Central midfielder", "Attacking midfielder")),
    ("Attacker", "ATT", 1, ("Right winger", "Left winger", "Centre forward")),
]

# Wakes the pages that are waiting for the next change.
_changed = threading.Condition()

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    name TEXT NOT NULL DEFAULT 'College Football League',
    venue TEXT NOT NULL DEFAULT '',
    event_date TEXT NOT NULL DEFAULT '',
    purse INTEGER NOT NULL DEFAULT 10000 CHECK(purse > 0),
    min_squad INTEGER NOT NULL DEFAULT 8,
    max_squad INTEGER NOT NULL DEFAULT 15,
    base_price INTEGER NOT NULL DEFAULT 200 CHECK(base_price > 0),
    first_seconds INTEGER NOT NULL DEFAULT 30,
    bid_seconds INTEGER NOT NULL DEFAULT 15,
    CHECK(max_squad >= min_squad)
);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL COLLATE NOCASE,
    colour TEXT NOT NULL,
    logo TEXT,
    purse INTEGER NOT NULL CHECK(purse >= 0)
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin','captain')),
    team_id INTEGER REFERENCES teams(id) ON DELETE CASCADE,
    CHECK((role = 'captain') = (team_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    position TEXT NOT NULL CHECK(position IN (
        'Goalkeeper', 'Right back', 'Centre back', 'Left back', 'Defensive midfielder',
        'Central midfielder', 'Attacking midfielder', 'Right winger', 'Left winger', 'Centre forward')),
    college TEXT NOT NULL DEFAULT '',
    jersey INTEGER,
    photo TEXT,
    base_price INTEGER NOT NULL CHECK(base_price > 0),
    matches INTEGER NOT NULL DEFAULT 0,
    goals INTEGER NOT NULL DEFAULT 0,
    assists INTEGER NOT NULL DEFAULT 0,
    clean_sheets INTEGER NOT NULL DEFAULT 0,
    saves INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN ('waiting','sold','unsold','captain')),
    team_id INTEGER REFERENCES teams(id),
    price INTEGER NOT NULL DEFAULT 0,
    sold_at TEXT,
    CHECK((status IN ('sold','captain')) = (team_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS bids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL,
    placed_at TEXT NOT NULL,
    UNIQUE(player_id, amount)
);
CREATE TABLE IF NOT EXISTS passes (
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    UNIQUE(player_id, team_id)
);
CREATE TABLE IF NOT EXISTS auction (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    player_id INTEGER REFERENCES players(id),
    position TEXT,
    state TEXT NOT NULL DEFAULT 'idle'
        CHECK(state IN ('idle','ready','running','paused','sold','unsold')),
    ends_at REAL,
    paused_ms INTEGER,
    round INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team1_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    team2_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    match_date TEXT NOT NULL,
    score1 INTEGER NOT NULL DEFAULT 0 CHECK(score1 >= 0),
    score2 INTEGER NOT NULL DEFAULT 0 CHECK(score2 >= 0),
    played INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO settings (id) VALUES (1);
INSERT OR IGNORE INTO auction (id) VALUES (1);
"""


def get_conn() -> sqlite3.Connection:
    """Open a connection with named columns and foreign keys switched on."""
    # [Concept: SQLite] Connection creation and foreign key pragma
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    """Create any missing tables, the settings row and the auction row."""
    # [Concept: SQLite] CREATE with PK/FK/NOT NULL/UNIQUE/CHECK, then conn.close()
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = get_conn()
    try:
        columns = [r["name"] for r in conn.execute("SELECT name FROM pragma_table_info('auction');")]
        older = conn.execute("SELECT 1 FROM pragma_table_info('players') WHERE name = 'sold_to';").fetchone()
        if older or (columns and "position" not in columns):
            raise SystemExit(f"{DB_PATH} is from the old version of this project. Move it away and start again.")
        conn.execute("PRAGMA journal_mode = WAL;")  # pages can read while a bid is being saved
        conn.executescript(SCHEMA)
    finally:
        conn.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Cursor]:
    """Run several statements as one: all are saved, or none are.

    BEGIN IMMEDIATE lets only one writer in at a time, so two bids can never
    both read the old price.
    """
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE;")
        try:
            yield cursor
        except BaseException:
            conn.rollback()
            raise
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    with _changed:
        _changed.notify_all()


def query(sql: str, params: tuple = ()) -> list[dict]:
    """Run one SELECT and return its rows as dictionaries."""
    conn = get_conn()
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def touch(cursor: sqlite3.Cursor) -> None:
    """Mark the live state as changed, so every open page refreshes."""
    cursor.execute("UPDATE auction SET version = version + 1 WHERE id = 1;")


def version() -> int:
    """Return the current version number of the live state."""
    return query("SELECT version FROM auction WHERE id = 1;")[0]["version"]


def wait_for_change(known: Optional[int], timeout: float) -> bool:
    """Wait until the live state differs from the version a page already has.

    Returns True as soon as it differs, or False after `timeout` seconds. The
    half-second recheck also catches changes made by another process, such as
    the command-line app.
    """
    deadline = time.monotonic() + timeout
    with _changed:
        while version() == known:
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            _changed.wait(min(left, 0.5))
    return True


def auction_started(cursor: sqlite3.Cursor) -> bool:
    """Tell whether the first player has already been shown."""
    row = cursor.execute(
        """
        SELECT (SELECT state != 'idle' OR round > 1 FROM auction)
            OR EXISTS(SELECT 1 FROM players WHERE status IN ('sold', 'unsold')) AS started;
        """
    ).fetchone()
    return bool(row["started"])
