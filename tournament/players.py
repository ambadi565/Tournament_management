"""Footballers: adding, editing, listing and spreadsheet import."""

import base64
import binascii
import csv
import io
import re
import sqlite3
import unicodedata
from typing import Any, Optional

import db
import settings
import uploads
from decorators import admin_only, log_action, login_required, timer

STATS: tuple[str, ...] = ("matches", "goals", "assists", "clean_sheets", "saves")
FIELDS: tuple[str, ...] = ("name", "position", "college", "jersey", "base_price", *STATS)

# A photo written inside the sheet is one very long cell: 5 MB becomes about 7 million letters.
csv.field_size_limit(uploads.MAX_BYTES * 3 // 2)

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
        row, error = clean({**dict(old), **data}, old["base_price"])  # keep what the form doesn't ask for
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


def _file_key(text: str) -> str:
    """Reduce a file name or a player's name to what matters, so 'Arjun Nair' finds 'arjun_nair.JPG'."""
    name = unicodedata.normalize("NFC", text).replace("\\", "/").rsplit("/", 1)[-1].lower()
    return re.sub(r"[\s_.-]+", "", re.sub(r"\.(jpe?g|png|webp|heic|heif|gif)$", "", name.strip()))


def _take_photo(photos: dict[str, str], wanted: str) -> Optional[str]:
    """Take the picture with this file name, with or without its ending, out of the chosen ones."""
    exact = [name for name in photos if name.lower() == wanted.strip().lower()]
    close = [name for name in photos if _file_key(wanted) and _file_key(name) == _file_key(wanted)]
    return photos.pop((exact or close)[0]) if exact or close else None


def _set_photo(cur: sqlite3.Cursor, player_id: int, photo: str) -> Optional[str]:
    """Give a player a new photo and return the old one."""
    old = cur.execute("SELECT photo FROM players WHERE id = ?;", (player_id,)).fetchone()["photo"]
    cur.execute("UPDATE players SET photo = ? WHERE id = ?;", (photo, player_id))
    return old


def _read_sheet(text: str) -> tuple[list[str], list[list[str]], str]:
    """Split a CSV file into its headings and its other rows, or say why it can't be used."""
    text = text.lstrip("\ufeff")
    first_line = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=first_line.count)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
    except csv.Error:
        return [], [], "The file couldn't be read. Look for a quotation mark that is never closed."
    if not rows:
        return [], [], "The file is empty."
    headings = ["_".join(h.strip().lower().split()) for h in rows[0]]
    if "name" not in headings or "position" not in headings:
        return [], [], "The first row must have the headings name and position."
    if headings[-1] == "photo":  # "data:image/png;base64,..." has separators of its own
        last = len(headings) - 1
        rows = [[*r[:last], delimiter.join(r[last:])] if r[last:last + 1] and r[last].startswith("data:") else r
                for r in rows]
    return headings, rows[1:], ""


def _is_inside(cell: str) -> bool:
    """Tell a picture written as base64 text from a file name."""
    return cell.startswith("data:") or (len(cell) > 255 and not cell.startswith("http"))


def _unpack(cell: str) -> Optional[str]:
    """Store a picture written as base64 text. Returns its stored name, or None if it is damaged."""
    try:
        content = base64.b64decode("".join(cell.split("base64,", 1)[-1].split()), validate=True)
    except (binascii.Error, ValueError):
        return None
    return uploads.save_bytes(content, "photo")


def pack_csv(text: str, pictures: dict[str, bytes]) -> tuple[str, list[str]]:
    """Write the pictures into the photo column as base64, so that one file holds everything.

    Returns:
        tuple[str, list[str]]: The new CSV text, and what went wrong.
    """
    headings, rows, error = _read_sheet(text)
    if error:
        return "", [error]
    if "photo" not in headings:
        headings = [*headings, "photo"]
    spot, problems, out = headings.index("photo"), [], io.StringIO()
    names = {name: name for name in pictures}
    writer = csv.writer(out)
    writer.writerow(headings)
    for number, cells in enumerate(rows, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        cells = [*cells, *[""] * (len(headings) - len(cells))]
        wanted = cells[spot].strip()
        if not _is_inside(wanted):
            found = _take_photo(names, wanted or cells[headings.index("name")])
            if found:
                kind = {"jpg": "jpeg"}.get(uploads.extension_of(pictures[found]), uploads.extension_of(pictures[found]))
                cells[spot] = f"data:image/{kind};base64,{base64.b64encode(pictures[found]).decode()}"
            elif wanted:
                problems.append(f"Row {number}: {wanted[:80]} wasn't among the pictures you chose")
        writer.writerow(cells)
    problems += [f"{name} matches no player in the file" for name in names]
    return out.getvalue(), problems


def add_photos(photos: dict[str, str]) -> int:
    """Give photos named after a player to that player. Takes the ones it used out of `photos`.

    Args:
        photos: Each picture's own file name, and the name it was stored under.
    """
    with db.transaction() as cur:
        by_name: dict[str, list[int]] = {}
        for row in cur.execute("SELECT id, name FROM players;"):
            by_name.setdefault(_file_key(row["name"]), []).append(row["id"])
        replaced = []
        for name in list(photos):
            ids = by_name.pop(_file_key(name), [])
            if len(ids) == 1:  # two players with one name: the auctioneer has to choose
                replaced.append(_set_photo(cur, ids[0], photos.pop(name)))
        db.touch(cur)
    for old in replaced:
        uploads.remove(old)
    return len(replaced)


def import_csv(text: str, photos: Optional[dict[str, str]] = None) -> tuple[int, int, list[str]]:
    """Add players from the text of a CSV file.

    Good rows are added even when others have mistakes. The photo column holds the
    picture itself as base64, or its file name. If it is empty, a picture named
    after the player is used.

    Args:
        text: The file's contents.
        photos: Each picture's own file name, and the name it was stored under.
            The ones that were used are taken out.

    Returns:
        tuple[int, int, list[str]]: Players added, photos used, and what went wrong.
    """
    photos = {} if photos is None else photos
    with_photos = bool(photos)
    headings, rows, unreadable = _read_sheet(text)
    if unreadable:
        return 0, 0, [unreadable]

    default_price = settings.get()["base_price"]
    added, used, problems, without, replaced = 0, 0, [], [], []
    with db.transaction() as cur:
        known = {
            (r["name"].lower(), r["college"].lower()): r["id"]
            for r in cur.execute("SELECT id, name, college FROM players;")
        }
        # [Concept: Loops] enumerate, with continue for rows to skip
        for number, cells in enumerate(rows, start=2):
            if not any(cell.strip() for cell in cells):
                continue
            data = dict(zip(headings, cells))
            row, error = clean(data, default_price)
            key = (row["name"].lower(), row.get("college", "").lower())
            wanted = (data.get("photo") or "").strip()
            inside = _is_inside(wanted)
            photo = None
            if not error:
                photo = _unpack(wanted) if inside else _take_photo(photos, wanted or row["name"])
                used += photo is not None
            if not error and key in known:
                if photo:  # the same file again, this time with the pictures
                    replaced.append(_set_photo(cur, known[key], photo))
                    continue
                error = f"{row['name']} is already in the list"
            if error:
                problems.append(f"Row {number}: {error}")
                continue
            known[key] = insert(cur, row, photo=photo)
            added += 1
            if wanted.lower().startswith(("http://", "https://")) and not photo:
                problems.append(f"Row {number}: {row['name']} was added without a photo. Links don't work: "
                                "download the picture and choose it with the others")
            elif inside and not photo:
                problems.append(f"Row {number}: {row['name']} was added without a photo. The picture in the file is "
                                "damaged or cut short. Excel does that, so don't open and save the file there")
            elif wanted and not photo:
                problems.append(f"Row {number}: {row['name']} was added without a photo. "
                                f"{wanted[:80]} wasn't among the pictures you chose")
            elif with_photos and not photo:
                without.append(row["name"])
        db.touch(cur)
    for old in replaced:
        uploads.remove(old)
    if without:
        problems.append(f"Added without a photo, because no picture has their name: {', '.join(without)}")
    return added, used, problems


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
    }
    print(add(data)[1])
