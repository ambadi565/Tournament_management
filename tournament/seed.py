"""Fill an empty database with sample teams and players, to try the site.

Run: python seed.py
"""

import random
import secrets

import auth
import db
import players
import teams

TEAMS: list[tuple[str, str, str, str]] = [
    ("Harbour Hawks", "#1d4ed8", "Nadia Rahman", "Central midfielder"),
    ("Hilltop Royals", "#6d28d9", "Joseph Mathew", "Centre back"),
    ("River Kings", "#0f766e", "Anil Varma", "Centre forward"),
    ("Coastal Chargers", "#b8430a", "Fathima Noor", "Goalkeeper"),
    ("Valley Tigers", "#8a5a00", "Suresh Pillai", "Defensive midfielder"),
    ("Metro Strikers", "#b0125b", "Dev Menon", "Left winger"),
]
FIRST = ["Arjun", "Rizwan", "Kiran", "Vishnu", "Sameer", "Rohan", "Aditya", "Faisal", "Manu", "Jobin"]
LAST = ["Nair", "Ali", "Das", "Raj", "Khan", "Thomas", "Kumar", "Shetty", "Babu", "Iyer"]
COLLEGES = ["City College", "Hill College", "St Mary's", "Lake View Institute"]


def seed_data() -> None:
    """Add 6 teams with captains, 40 players and an auctioneer. Never touches real data."""
    db.init_db()
    if teams.all_teams() or players.all_players():
        raise SystemExit("This database already has teams or players, so nothing was added.")

    # [Concept: Sequences] list of (username, password) tuples to print at the end
    logins: list[tuple[str, str]] = []
    if not auth.has_admin():
        password = secrets.token_hex(4)
        auth.create_user("auctioneer", password, "admin")
        logins.append(("auctioneer", password))
    for name, colour, captain, position in TEAMS:
        username, password = captain.split()[0].lower(), secrets.token_hex(4)
        team_id, message = teams.create(name, colour, {"name": captain, "position": position}, username, password)
        if team_id is None:
            raise SystemExit(message)
        logins.append((username, password))

    for i in range(40):
        position = list(db.POSITIONS)[i % len(db.POSITIONS)]  # four players for each position
        keeper = position == "Goalkeeper"
        players.add({
            "name": f"{FIRST[i % 10]} {LAST[(i + i // 10) % 10]}",
            "position": position,
            "college": COLLEGES[i % 4],
            "jersey": i + 1,
            "matches": random.randint(8, 50),
            "goals": 0 if keeper else random.randint(0, 25),
            "assists": 0 if keeper else random.randint(0, 20),
            "clean_sheets": random.randint(2, 15) if keeper else 0,
            "saves": random.randint(30, 110) if keeper else 0,
        })

    print("Added 6 teams and 40 players. Sample logins, shown only once:")
    for username, password in logins:
        print(f"  {username:<10} {password}")


if __name__ == "__main__":
    seed_data()
