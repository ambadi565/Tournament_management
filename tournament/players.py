"""Footballers: adding, editing, listing and spreadsheet import."""

import csv
import io
import sqlite3
from typing import Any, Optional

import db
import settings
from decorators import admin_only, log_action, login_required, timer

STATS: tuple[str, ...] = ("matches", "goals", "assists", "clean_sheets", "saves")
FIELDS: tuple[str, ...] = ("name", "position", "college", "jersey", "base_price", *STATS)

# [Concept: Data types] dict of codes and other words people type in spreadsheets
SHORT_FORMS: dict[str, str] = {
    **{name.lower(): name for name in db.POSITIONS},
    **{code.lower(): name for name, code in db.POSITIONS.items()},
    "keeper": "Goalkeeper", "goal keeper": "Goalkeeper",
    "rwb": "Right back", "lwb": "Left back",
    "dm": "Defensive midfielder", "am": "Attacking midfielder", "cmf": "Central midfielder",
    "rm": "Right winger", "right wing": "Right winger", "lm": "Left winger", "left wing": "Left winger",
    "st": "Centre forward", "striker": "Centre forward", "forward": "Centre forward", "fw": "Centre forward",
}


def clean(data: dict[str, Any], default_price: int) -> tuple[dict[str, Any], str]:
    """Check the details of one player.

    Returns:
        tuple[dict, str]: The tidied details and an empty string, or an error message.
    """
    # [Concept: Strings] split(), join(), strip(), lower(), title()
    row: dict[str, Any] = {"name": " ".join(str(data.get("name") or "").split())}
    if not row["name"]:
        return row, "name is missing"
    if len(row["name"]) > 60:
        return row, "name is too long"
    position = " ".join(str(data.get("position") or "").lower().replace("-", " ").split())
    row["position"] = SHORT_FORMS.get(position.replace("center", "centre"), "")
    if not row["position"]:
        return row, f"position must be one of {', '.join(db.POSITIONS.values())}"
    row["college"] = " ".join(str(data.get("college") or "").split())[:80]

    limits = {"jersey": (None, 0, 999), "base_price": (default_price, 1, 1_000_000_000)}
    limits.update({stat: (0, 0, 9999) for stat in STATS})
    for key, (default, low, high) in limits.items():
        text = str(data.get(key) if data.get(key) is not None else "").strip()
        if not text:
            row[key] = default
            continue
        label = key.replace("_", " ")
        try:
            number = float(text.replace(",", ""))  # spreadsheets write 1,000 and 7.0
            row[key] = int(number)
            if row[key] != number:
                raise ValueError
        except (ValueError, OverflowError):
            return row, f"{label} must be a whole number"
        if not low <= row[key] <= high:
            return row, f"{label} must be between {low:,} and {high:,}"
    return row, ""


def insert(cur: sqlite3.Cursor, row: dict[str, Any], **extra: Any) -> int:
    """Store checked details inside an open transaction and return the new id."""
    values = {**row, **extra}
    # [Concept: SQLite] Parameterized INSERT; column names come from this file, never from users
    cur.execute(
        f"INSERT INTO players ({', '.join(values)}) VALUES ({', '.join('?' * len(values))});",
        tuple(values.values()),
    )
    return int(cur.lastrowid)


def _sentence(message: str) -> str:
    """Turn an error fragment into a sentence for a form."""
    return message[0].upper() + message[1:] + "." if message else ""


def add(data: dict[str, Any], photo: Optional[str] = None) -> tuple[Optional[int], str]:
    """Add one player to the auction list."""
    row, error = clean(data, settings.get()["base_price"])
    if error:
        return None, _sentence(error)
    with db.transaction() as cur:
        player_id = insert(cur, row, photo=photo)
        db.touch(cur)
    return player_id, f"{row['name']} added."


def update(player_id: int, data: dict[str, Any], photo: Optional[str] = None) -> tuple[bool, str]:
    """Change a player's details. The base price is fixed once they have been shown."""
    with db.transaction() as cur:
        old = cur.execute("SELECT * FROM players WHERE id = ?;", (player_id,)).fetchone()
        if old is None:
            return False, "That player no longer exists."
        row, error = clean(data, old["base_price"])
        if error:
            return False, _sentence(error)
        on_stage = cur.execute("SELECT player_id FROM auction WHERE id = 1;").fetchone()["player_id"] == player_id
        if row["base_price"] != old["base_price"] and (on_stage or old["status"] not in ("waiting", "unsold")):
            return False, "The base price can't change once the player has been shown."
        row["photo"] = photo or old["photo"]
        cur.execute(
            f"UPDATE players SET {', '.join(k + ' = ?' for k in row)} WHERE id = ?;", (*row.values(), player_id)
        )
        db.touch(cur)
    return True, f"{row['name']} saved."


def delete(player_id: int) -> tuple[bool, str]:
    """Remove a player who hasn't been sold and isn't being auctioned right now."""
    with db.transaction() as cur:
        row = cur.execute(
            "SELECT name, status, id = (SELECT player_id FROM auction) AS on_stage FROM players WHERE id = ?;",
            (player_id,),
        ).fetchone()
        if row is None:
            return False, "That player no longer exists."
        if row["status"] not in ("waiting", "unsold") or row["on_stage"]:
            return False, f"{row['name']} can't be removed now."
        cur.execute("DELETE FROM players WHERE id = ?;", (player_id,))
        db.touch(cur)
    return True, f"{row['name']} removed."


def get(player_id: int) -> Optional[dict[str, Any]]:
    """Return one player, or None."""
    rows = db.query("SELECT * FROM players WHERE id = ?;", (player_id,))
    return rows[0] if rows else None


def all_players(status: Optional[str] = None) -> list[dict[str, Any]]:
    """List players in auction order, with the team that bought them."""
    # [Concept: SQLite] SELECT with LEFT JOIN
    return db.query(
        """
        SELECT p.*, t.name AS team, t.colour AS team_colour
        FROM players p LEFT JOIN teams t ON p.team_id = t.id
        WHERE ? IS NULL OR p.status = ?
        ORDER BY p.id;
        """,
        (status, status),
    )


def import_csv(text: str) -> tuple[int, list[str]]:
    """Add players from the text of a CSV file.

    Good rows are added even when others have mistakes.

    Returns:
        tuple[int, list[str]]: How many were added, and one message per bad row.
    """
    text = text.lstrip("\ufeff")
    first_line = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=first_line.count)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error:
        return 0, ["The file couldn't be read. Look for a quotation mark that is never closed."]
    if not rows:
        return 0, ["The file is empty."]
    headings = ["_".join(h.strip().lower().split()) for h in rows[0]]
    if "name" not in headings or "position" not in headings:
        return 0, ["The first row must have the headings name and position."]

    default_price = settings.get()["base_price"]
    added, problems = 0, []
    with db.transaction() as cur:
        known = {
            (r["name"].lower(), r["college"].lower()) for r in cur.execute("SELECT name, college FROM players;")
        }
        # [Concept: Loops] enumerate, with continue for rows to skip
        for number, cells in enumerate(rows[1:], start=2):
            if not any(cell.strip() for cell in cells):
                continue
            row, error = clean(dict(zip(headings, cells)), default_price)
            key = (row["name"].lower(), row.get("college", "").lower())
            if not error and key in known:
                error = f"{row['name']} is already in the list"
            if error:
                problems.append(f"Row {number}: {error}")
                continue
            insert(cur, row)
            known.add(key)
            added += 1
        db.touch(cur)
    return added, problems


# [Concept: Decorators] Stacked decorators on a command-line action
@login_required
@admin_only
@log_action
@timer
def add_player() -> None:
    """Ask for one player's details in the terminal."""
    print("\n--- Add a player ---")
    data = {
        "name": input("Name: "),
        "position": input(f"Position ({'/'.join(db.POSITIONS.values())}): "),
        "college": input("College (optional): "),
        "base_price": input("Base price (empty for the usual one): "),
    }
    print(add(data)[1])
