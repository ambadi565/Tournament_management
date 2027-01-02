"""Teams, their captains and their squads."""

import getpass
import sqlite3
from typing import Any, Optional

import auth
import db
import players
from decorators import admin_only, log_action, login_required, timer

MAX_TEAMS: int = 12

# Dark enough for white text on top (contrast 4.5:1 or more).
COLOURS: dict[str, str] = {
    "#1d4ed8": "Blue", "#6d28d9": "Purple", "#0f766e": "Teal", "#b8430a": "Orange",
    "#8a5a00": "Gold", "#b0125b": "Pink", "#b91c1c": "Red", "#15703a": "Green",
    "#0b6a94": "Sky", "#5b4636": "Brown", "#3f4a5a": "Slate", "#1e2a5a": "Navy",
}


def _problem(cur: sqlite3.Cursor, team_id: int, name: str, colour: str, username: str) -> str:
    """Return why a team can't use these details, or an empty string."""
    if not name:
        return "Enter a team name."
    if len(name) > 40:
        return "The team name is too long."
    if colour not in COLOURS:
        return "Choose one of the team colours."
    if cur.execute("SELECT 1 FROM teams WHERE name = ? AND id != ?;", (name, team_id)).fetchone():
        return "Another team already has that name."
    if cur.execute("SELECT 1 FROM teams WHERE colour = ? AND id != ?;", (colour, team_id)).fetchone():
        return "Another team already uses that colour."
    if cur.execute(
        "SELECT 1 FROM users WHERE username = ? AND COALESCE(team_id, 0) != ?;", (username, team_id)
    ).fetchone():
        return "Someone else already has that username."
    return ""


def create(
    name: str,
    colour: str,
    captain: dict[str, Any],
    username: str,
    password: str,
    logo: Optional[str] = None,
    captain_photo: Optional[str] = None,
) -> tuple[Optional[int], str]:
    """Create a team, its captain and the captain's login. Saves all of them or none."""
    name, username = " ".join(name.split()), username.strip()
    with db.transaction() as cur:
        if db.auction_started(cur):
            return None, "Teams can't be added once the auction has started."
        if cur.execute("SELECT COUNT(*) FROM teams;").fetchone()[0] >= MAX_TEAMS:
            return None, f"There can be at most {MAX_TEAMS} teams."
        rules = cur.execute("SELECT purse, base_price FROM settings;").fetchone()
        row, error = players.clean(captain, rules["base_price"])
        problem = (
            _problem(cur, 0, name, colour, username)
            or (f"Captain: {error}." if error else "")
            or auth.account_error(username, password)
        )
        if problem:
            return None, problem
        cur.execute(
            "INSERT INTO teams (name, colour, logo, purse) VALUES (?, ?, ?, ?);", (name, colour, logo, rules["purse"])
        )
        team_id = int(cur.lastrowid)
        players.insert(cur, row, status="captain", team_id=team_id, photo=captain_photo)
        auth.insert_user(cur, username, password, "captain", team_id)
        db.touch(cur)
    return team_id, f"{name} added."


def update(
    team_id: int,
    name: str,
    colour: str,
    captain: dict[str, Any],
    username: str,
    password: str = "",
    logo: Optional[str] = None,
    captain_photo: Optional[str] = None,
) -> tuple[bool, str]:
    """Change a team. An empty password keeps the old one."""
    name, username = " ".join(name.split()), username.strip()
    with db.transaction() as cur:
        old = cur.execute("SELECT * FROM teams WHERE id = ?;", (team_id,)).fetchone()
        if old is None:
            return False, "That team no longer exists."
        before = cur.execute("SELECT * FROM players WHERE team_id = ? AND status = 'captain';", (team_id,)).fetchone()
        row, error = players.clean({**dict(before), **captain}, 1)  # keep what the form doesn't ask for
        row.pop("base_price", None)
        problem = (
            _problem(cur, team_id, name, colour, username)
            or (f"Captain: {error}." if error else "")
            or auth.account_error(username, password or "x" * auth.MIN_PASSWORD)
        )
        if problem:
            return False, problem
        cur.execute(
            "UPDATE teams SET name = ?, colour = ?, logo = ? WHERE id = ?;",
            (name, colour, logo or old["logo"], team_id),
        )
        if captain_photo:
            row["photo"] = captain_photo
        cur.execute(
            f"UPDATE players SET {', '.join(k + ' = ?' for k in row)} WHERE team_id = ? AND status = 'captain';",
            (*row.values(), team_id),
        )
        cur.execute("UPDATE users SET username = ? WHERE team_id = ?;", (username, team_id))
        if password:
            cur.execute(
                "UPDATE users SET password_hash = ? WHERE team_id = ?;",
                (auth.generate_password_hash(password), team_id),
            )
        db.touch(cur)
    return True, f"{name} saved."


def delete(team_id: int) -> tuple[bool, str]:
    """Remove a team with its captain, login and fixtures, before the auction starts."""
    with db.transaction() as cur:
        row = cur.execute("SELECT name FROM teams WHERE id = ?;", (team_id,)).fetchone()
        if row is None:
            return False, "That team no longer exists."
        if db.auction_started(cur):
            return False, "Teams can't be removed once the auction has started."
        cur.execute("DELETE FROM players WHERE team_id = ?;", (team_id,))
        cur.execute("DELETE FROM teams WHERE id = ?;", (team_id,))
        db.touch(cur)
    return True, f"{row['name']} removed."


def all_teams() -> list[dict[str, Any]]:
    """List teams with their captain, login name and squad size."""
    # [Concept: SQLite] JOIN and a correlated COUNT
    return db.query(
        """
        SELECT t.id, t.name, t.colour, t.logo, t.purse, u.username,
               c.name AS captain, c.id AS captain_id,
               (SELECT COUNT(*) FROM players p WHERE p.team_id = t.id) AS size
        FROM teams t
        JOIN players c ON c.team_id = t.id AND c.status = 'captain'
        JOIN users u ON u.team_id = t.id
        ORDER BY t.id;
        """
    )


def squad(team_id: int) -> list[dict[str, Any]]:
    """List a team's players, captain first."""
    return db.query("SELECT * FROM players WHERE team_id = ? ORDER BY status != 'captain', id;", (team_id,))


# [Concept: Decorators] Stacked decorators on a command-line action
@login_required
@admin_only
@log_action
@timer
def create_team() -> None:
    """Ask for a team, its captain and their login in the terminal."""
    print("\n--- Add a team ---")
    used = {t["colour"] for t in all_teams()}
    # [Concept: Sequences] list built from the dict of colours
    free = [(code, label) for code, label in COLOURS.items() if code not in used]
    if not free:
        print(f"There can be at most {MAX_TEAMS} teams.")
        return
    name = input("Team name: ")
    print("Colours: " + ", ".join(label for _, label in free))
    wanted = input("Colour: ").strip().lower()
    colour = next((code for code, label in free if label.lower() == wanted), "")
    captain = {
        "name": input("Captain's name: "),
        "position": input(f"Captain's position ({'/'.join(db.POSITIONS.values())}): "),
    }
    username = input("Captain's username: ")
    password = getpass.getpass("Captain's password: ")
    print(create(name, colour, captain, username, password)[1])
