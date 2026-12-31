"""The football points table."""

from typing import Any

import db


def table(min_played: int = 0) -> list[dict[str, Any]]:
    """Work out the points table: 3 for a win, 1 for a draw.

    Teams level on points are split by goal difference, then goals scored, then name.

    Args:
        min_played: Leave out teams with fewer matches than this.
    """
    # [Concept: SQLite] Subquery with UNION ALL, LEFT JOIN, CASE WHEN, GROUP BY and HAVING
    rows = db.query(
        """
        SELECT t.id AS team_id, t.name AS team, t.colour, t.logo,
               COUNT(r.team_id) AS played,
               SUM(CASE WHEN r.gf > r.ga THEN 1 ELSE 0 END) AS won,
               SUM(CASE WHEN r.gf = r.ga THEN 1 ELSE 0 END) AS drawn,
               SUM(CASE WHEN r.gf < r.ga THEN 1 ELSE 0 END) AS lost,
               COALESCE(SUM(r.gf), 0) AS gf,
               COALESCE(SUM(r.ga), 0) AS ga
        FROM teams t
        LEFT JOIN (
            SELECT team1_id AS team_id, score1 AS gf, score2 AS ga FROM matches WHERE played = 1
            UNION ALL
            SELECT team2_id, score2, score1 FROM matches WHERE played = 1
        ) r ON r.team_id = t.id
        GROUP BY t.id
        HAVING COUNT(r.team_id) >= ?;
        """,
        (min_played,),
    )
    for row in rows:
        row["gd"] = row["gf"] - row["ga"]
        row["points"] = row["won"] * 3 + row["drawn"]
    # [Concept: Lambda] Sort by several columns at once, biggest first
    return sorted(rows, key=lambda r: (-r["points"], -r["gd"], -r["gf"], r["team"].lower()))
