"""Files to download: squads, points table and a full copy of the tournament."""

# [Concept: Modules] json, csv and os modules for files
import csv
import json
import os
from typing import Any

import db
import matches
import players
import settings
import standings
import teams


def _path(name: str) -> str:
    """Return where an exported file is written."""
    folder = os.path.join(db.DATA_DIR, "exports")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, name)


# [Concept: Recursion] The function calls itself for each level: teams, then their players
def recursive_report(items: list[dict[str, Any]], depth: int = 0) -> list[str]:
    """Turn nested items into indented lines of text."""
    lines: list[str] = []
    for item in items:
        lines.append("  " * depth + f"- {item['name']}")
        lines += recursive_report(item.get("children", []), depth + 1)
    return lines


def squad_tree() -> list[dict[str, Any]]:
    """Build the nested list of teams and players for recursive_report."""
    return [
        {
            "name": f"{t['name']} ({t['purse']:,} left)",
            "children": [
                {"name": f"{p['name']}, {p['position']}, {'captain' if p['status'] == 'captain' else format(p['price'], ',')}"}
                for p in teams.squad(t["id"])
            ],
        }
        for t in teams.all_teams()
    ]


def _safe(value: Any) -> Any:
    """Stop spreadsheet programs from running a name as a formula."""
    return "'" + value if isinstance(value, str) and value[:1] in "=+-@\t" and value else value


def _write_csv(name: str, headings: list[str], rows: list[list[Any]]) -> str:
    # [Concept: File handling] CSV export (csv.writer) with open(...)
    path = _path(name)
    with open(path, "w", newline="", encoding="utf-8-sig") as file:  # utf-8-sig so Excel shows accents
        writer = csv.writer(file)
        writer.writerow(headings)
        writer.writerows([_safe(cell) for cell in row] for row in rows)
    return path


def export_squads() -> str:
    """Write every squad to squads.csv and return its path."""
    rows = [
        [t["name"], p["name"], p["position"], p["college"], p["jersey"], "Captain" if p["status"] == "captain" else "", p["price"]]
        for t in teams.all_teams()
        for p in teams.squad(t["id"])
    ]
    return _write_csv("squads.csv", ["Team", "Player", "Position", "College", "Jersey", "Captain", "Price"], rows)


def export_table() -> str:
    """Write the points table to points-table.csv and return its path."""
    keys = ["team", "played", "won", "drawn", "lost", "gf", "ga", "gd", "points"]
    headings = ["Team", "Played", "Won", "Drawn", "Lost", "Goals for", "Goals against", "Goal difference", "Points"]
    return _write_csv("points-table.csv", headings, [[row[k] for k in keys] for row in standings.table()])


def export_json() -> str:
    """Write the whole tournament to tournament.json and return its path."""
    data = {
        "settings": settings.get(),
        "teams": [{k: v for k, v in t.items() if k != "username"} for t in teams.all_teams()],
        "players": players.all_players(),
        "matches": matches.all_matches(),
        "points_table": standings.table(),
    }
    # [Concept: File handling] JSON export (json.dump) with open(...)
    path = _path("tournament.json")
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
    return path
