"""Fixtures, dates and scores."""

# [Concept: Modules] random and datetime modules
import random
from datetime import date, timedelta
from typing import Any, Optional

import db
from decorators import admin_only, log_action, login_required


def generate(first_day: Optional[date] = None) -> tuple[bool, str]:
    """Make a fixture list where every team meets every other team once.

    Each day is one round, so no team plays twice on the same day. Making the
    list again replaces the old one, unless a score has already been entered.
    """
    with db.transaction() as cur:
        ids: list[Optional[int]] = [r["id"] for r in cur.execute("SELECT id FROM teams ORDER BY id;")]
        if len(ids) < 2:
            return False, "Add at least 2 teams first."
        if cur.execute("SELECT 1 FROM matches WHERE played = 1;").fetchone():
            return False, "Scores have been entered, so the fixtures can't be made again."
        cur.execute("DELETE FROM matches;")

        random.shuffle(ids)
        if len(ids) % 2:
            ids.append(None)  # the team paired with None rests that day
        # [Concept: datetime] fromisoformat(), today() and timedelta
        event = cur.execute("SELECT event_date FROM settings;").fetchone()["event_date"]
        start = first_day or (date.fromisoformat(event) if event else date.today()) + timedelta(days=1)
        half = len(ids) // 2
        # [Concept: Loops] Nested loops: days, then the pairs of each day
        for day in range(len(ids) - 1):
            for i in range(half):
                home, away = ids[i], ids[-1 - i]
                if home is not None and away is not None:
                    cur.execute(
                        "INSERT INTO matches (team1_id, team2_id, match_date) VALUES (?, ?, ?);",
                        (home, away, (start + timedelta(days=day)).isoformat()),
                    )
            ids = [ids[0], ids[-1], *ids[1:-1]]  # the first team stays, the others move round
    return True, "Fixtures are ready."


def all_matches() -> list[dict[str, Any]]:
    """List matches in date order with both teams' names, colours and logos."""
    # [Concept: SQLite] JOIN the teams table twice
    return db.query(
        """
        SELECT m.*, t1.name AS team1, t2.name AS team2, t1.colour AS colour1, t2.colour AS colour2,
               t1.logo AS logo1, t2.logo AS logo2
        FROM matches m
        JOIN teams t1 ON m.team1_id = t1.id
        JOIN teams t2 ON m.team2_id = t2.id
        ORDER BY m.match_date, m.id;
        """
    )


def _change(sql: str, params: tuple, done: str) -> tuple[bool, str]:
    """Run one UPDATE on a match and report whether the match exists."""
    with db.transaction() as cur:
        cur.execute(sql, params)
        found = cur.rowcount == 1
    return (True, done) if found else (False, "That match no longer exists.")


def set_score(match_id: int, score1: int, score2: int) -> tuple[bool, str]:
    """Enter or correct a score."""
    if not (0 <= score1 <= 99 and 0 <= score2 <= 99):
        return False, "Scores must be between 0 and 99."
    return _change(
        "UPDATE matches SET score1 = ?, score2 = ?, played = 1 WHERE id = ?;",
        (score1, score2, match_id),
        "Score saved.",
    )


def clear_score(match_id: int) -> tuple[bool, str]:
    """Turn a match entered by mistake back into a fixture."""
    return _change("UPDATE matches SET score1 = 0, score2 = 0, played = 0 WHERE id = ?;", (match_id,), "Score removed.")


def set_date(match_id: int, day: str) -> tuple[bool, str]:
    """Move a match to another day."""
    try:
        clean = date.fromisoformat(day).isoformat()
    except ValueError:
        return False, "Choose a valid date."
    return _change("UPDATE matches SET match_date = ? WHERE id = ?;", (clean, match_id), "Date saved.")


@login_required
@admin_only
@log_action
def enter_result() -> None:
    """Ask for a score in the terminal."""
    waiting = [m for m in all_matches() if not m["played"]]
    if not waiting:
        print("No matches are waiting for a score.")
        return
    for m in waiting:
        print(f"[{m['id']}] {m['match_date']}  {m['team1']} v {m['team2']}")
    try:
        match_id = int(input("Match number: "))
        score1 = int(input("Goals for the first team: "))
        score2 = int(input("Goals for the second team: "))
    except ValueError:
        print("Enter whole numbers.")
        return
    print(set_score(match_id, score1, score2)[1])
