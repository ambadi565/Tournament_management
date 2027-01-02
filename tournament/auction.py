"""The auction itself: who may bid, how much, and until when.

Every change happens inside one database transaction, and the server's clock
alone decides when time is up. The `now` arguments exist so tests can control time.
"""

import random
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Optional

import db
from decorators import admin_only, log_action, login_required

Result = tuple[bool, str]
OPEN: tuple[str, ...] = ("ready", "running", "paused")
MOVED_ON: Result = (False, "That player is no longer up for auction.")

_cache: dict[str, Any] = {}
_cache_lock = threading.Lock()


# [Concept: *args and **kwargs] Any number of bids, with any details
def log_bid(*bids: Any, **details: Any) -> None:
    """Print bids with details such as player and team, for the command-line app."""
    text = ", ".join(f"{key}: {value}" for key, value in details.items())
    # [Concept: Loops] for loop over the bids
    for bid in bids:
        print(f"[BID] {bid} ({text})")


def step(amount: int) -> int:
    """Return how much the price goes up by: small steps first, bigger ones once a player is expensive."""
    # [Concept: Control] if/elif/else
    if amount < 200:
        return 20
    elif amount < 400:
        return 40
    elif amount < 600:
        return 60
    elif amount < 800:
        return 80
    else:
        return 100


def first_bid(base_price: int) -> int:
    """Return the first bid for a player: one step above the base price."""
    return base_price + step(base_price)


def max_bid(purse: int, size: int, min_squad: int, max_squad: int, base_price: int) -> int:
    """Return the most a team can pay now and still fill its smallest squad with single first bids."""
    if size >= max_squad:
        return 0
    # [Concept: Operators] Arithmetic on the money kept back for empty places
    still_needed = max(0, min_squad - size - 1)
    return max(0, purse - first_bid(base_price) * still_needed)


# --- Reading the current situation ---


def _auction(cur: sqlite3.Cursor) -> sqlite3.Row:
    return cur.execute("SELECT * FROM auction WHERE id = 1;").fetchone()


def _settings(cur: sqlite3.Cursor) -> sqlite3.Row:
    return cur.execute("SELECT * FROM settings WHERE id = 1;").fetchone()


def _last_bid(cur: sqlite3.Cursor, player_id: Optional[int]) -> Optional[sqlite3.Row]:
    return cur.execute(
        "SELECT id, team_id, amount FROM bids WHERE player_id = ? ORDER BY id DESC LIMIT 1;", (player_id,)
    ).fetchone()


def _full_time(cur: sqlite3.Cursor, player_id: int) -> int:
    """Return the full timer length in seconds: longer until the first bid arrives."""
    rules = _settings(cur)
    return rules["bid_seconds"] if _last_bid(cur, player_id) else rules["first_seconds"]


def _time_up(auction: sqlite3.Row, now: float) -> bool:
    return auction["state"] == "running" and now >= auction["ends_at"]


def _set(cur: sqlite3.Cursor, state: str, ends_at: Optional[float] = None, paused_ms: Optional[int] = None) -> None:
    """Move the auction to a new state and tell every page."""
    cur.execute(
        "UPDATE auction SET state = ?, ends_at = ?, paused_ms = ? WHERE id = 1;", (state, ends_at, paused_ms)
    )
    db.touch(cur)


def _clock(now: Optional[float]) -> float:
    return time.time() if now is None else now


# --- Timer controls, for the auctioneer ---


def start_timer(player_id: int, now: Optional[float] = None) -> Result:
    """Open bidding for every team and start the first countdown."""
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id:
            return MOVED_ON
        if auction["state"] != "ready":
            return False, "The timer has already been started."
        _set(cur, "running", _clock(now) + _full_time(cur, player_id))
    return True, "Bidding is open."


def pause_timer(player_id: int, now: Optional[float] = None) -> Result:
    """Freeze the countdown and stop bidding."""
    now = _clock(now)
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id:
            return MOVED_ON
        if auction["state"] != "running":
            return False, "The timer isn't running."
        if _time_up(auction, now):
            return False, "Time is already up."
        _set(cur, "paused", paused_ms=round((auction["ends_at"] - now) * 1000))
    return True, "Paused."


def resume_timer(player_id: int, now: Optional[float] = None) -> Result:
    """Carry on from the second where the countdown was paused."""
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id:
            return MOVED_ON
        if auction["state"] != "paused":
            return False, "The timer isn't paused."
        _set(cur, "running", _clock(now) + auction["paused_ms"] / 1000)
    return True, "Bidding is open again."


def _refill(cur: sqlite3.Cursor, player_id: int, state: str, now: float) -> None:
    """Put the full time back on the clock. A paused clock stays paused."""
    full = _full_time(cur, player_id)
    if state == "paused":
        _set(cur, "paused", paused_ms=full * 1000)
    else:
        _set(cur, "running", now + full)


def restart_timer(player_id: int, now: Optional[float] = None) -> Result:
    """Give the teams the full time again."""
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id:
            return MOVED_ON
        if auction["state"] not in ("running", "paused"):
            return False, "Start the timer first."
        _refill(cur, player_id, auction["state"], _clock(now))
    return True, "Timer restarted."


# --- Bidding, for the captains ---


def place_bid(team_id: int, player_id: int, amount: int, now: Optional[float] = None) -> Result:
    """Accept or refuse one bid. The amount must be exactly the next price."""
    with db.transaction() as cur:
        now = _clock(now)  # read after waiting for the lock, so late bids stay late
        auction = _auction(cur)
        if auction["player_id"] != player_id or auction["state"] in ("idle", "sold", "unsold"):
            return MOVED_ON
        if auction["state"] == "ready":
            return False, "Wait for the auctioneer to start the timer."
        if auction["state"] == "paused":
            return False, "The auction is paused."
        if _time_up(auction, now):
            return False, "Time is up."

        team = cur.execute(
            "SELECT purse, (SELECT COUNT(*) FROM players WHERE team_id = teams.id) AS size FROM teams WHERE id = ?;",
            (team_id,),
        ).fetchone()
        if team is None:
            return False, "That team no longer exists."
        last = _last_bid(cur, player_id)
        # [Concept: Operators] Identity (is not None), logical (and) and relational (==)
        if last is not None and last["team_id"] == team_id:
            return False, "You already have the highest bid."
        base = cur.execute("SELECT base_price FROM players WHERE id = ?;", (player_id,)).fetchone()["base_price"]
        if amount != (last["amount"] + step(last["amount"]) if last else first_bid(base)):
            return False, "Someone bid first. Check the new price."
        rules = _settings(cur)
        limit = max_bid(team["purse"], team["size"], rules["min_squad"], rules["max_squad"], rules["base_price"])
        if team["size"] >= rules["max_squad"]:
            return False, "Your squad is full."
        if amount > limit:
            return False, f"The most you can bid is {limit:,}."

        cur.execute(
            "INSERT INTO bids (player_id, team_id, amount, placed_at) VALUES (?, ?, ?, ?);",
            (player_id, team_id, amount, datetime.now().isoformat(timespec="milliseconds")),
        )
        cur.execute("DELETE FROM passes WHERE player_id = ? AND team_id = ?;", (player_id, team_id))
        _set(cur, "running", now + rules["bid_seconds"])
    return True, "Your bid is in."


def say_no(team_id: int, player_id: int) -> Result:
    """Note that a team doesn't want this player. They can still change their mind."""
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id or auction["state"] not in OPEN:
            return MOVED_ON
        last = _last_bid(cur, player_id)
        if last is not None and last["team_id"] == team_id:
            return False, "You have the highest bid."
        cur.execute("INSERT OR IGNORE INTO passes (player_id, team_id) VALUES (?, ?);", (player_id, team_id))
        db.touch(cur)
    return True, "You said no to this player."


# --- Decisions, for the auctioneer ---


def undo_bid(player_id: int, amount: Optional[int] = None, now: Optional[float] = None) -> Result:
    """Take back the last bid and give the teams the full time again.

    `amount` is the bid the auctioneer's page is showing. If a newer bid has
    arrived since, nothing is removed.
    """
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id or auction["state"] not in OPEN:
            return MOVED_ON
        last = _last_bid(cur, player_id)
        if last is None:
            return False, "There is no bid to undo."
        if amount is not None and last["amount"] != amount:
            return False, f"A new bid of {last['amount']:,} came in, so nothing was removed."
        cur.execute("DELETE FROM bids WHERE id = ?;", (last["id"],))
        _refill(cur, player_id, auction["state"], _clock(now))
    return True, "Last bid removed."


def sell(player_id: int, now: Optional[float] = None) -> Result:
    """Give the player to the leading team and take the price from its budget."""
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id or auction["state"] not in OPEN:
            return MOVED_ON
        if not _time_up(auction, _clock(now)):
            return False, "Wait for the timer to finish."
        last = _last_bid(cur, player_id)
        if last is None:
            return False, "Nobody has bid for this player."
        # [Concept: SQLite] Both updates are saved together or not at all
        cur.execute(
            "UPDATE players SET status = 'sold', team_id = ?, price = ?, sold_at = ? WHERE id = ?;",
            (last["team_id"], last["amount"], datetime.now().isoformat(timespec="seconds"), player_id),
        )
        cur.execute("UPDATE teams SET purse = purse - ? WHERE id = ?;", (last["amount"], last["team_id"]))
        _set(cur, "sold")
    return True, "Sold."


def mark_unsold(player_id: int, now: Optional[float] = None) -> Result:
    """Put a player nobody bid for aside for the next round."""
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id or auction["state"] not in OPEN:
            return MOVED_ON
        if not _time_up(auction, _clock(now)):
            return False, "Wait for the timer to finish."
        if _last_bid(cur, player_id) is not None:
            return False, "A team has bid for this player."
        cur.execute("UPDATE players SET status = 'unsold' WHERE id = ?;", (player_id,))
        _set(cur, "unsold")
    return True, "Unsold."


def undo_sale(player_id: int, now: Optional[float] = None) -> Result:
    """Reverse Sold or Unsold, until the next player is shown.

    A sale comes back paused with the full time, so the auctioneer decides when to go on.
    """
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != player_id or auction["state"] not in ("sold", "unsold"):
            return False, "There is no result to undo."
        if auction["state"] == "sold":
            cur.execute(
                """
                UPDATE teams SET purse = purse + (SELECT price FROM players WHERE id = ?)
                WHERE id = (SELECT team_id FROM players WHERE id = ?);
                """,
                (player_id, player_id),
            )
        cur.execute(
            "UPDATE players SET status = 'waiting', team_id = NULL, price = 0, sold_at = NULL WHERE id = ?;",
            (player_id,),
        )
        if auction["state"] == "sold":
            _refill(cur, player_id, "paused", _clock(now))
        else:
            _set(cur, "ready")
    return True, "Result undone."


def show_next(expected_player_id: Optional[int], position: Optional[str] = None) -> Result:
    """Draw a random waiting player from the chosen group, such as Defender, with bidding closed.

    Without a new `position`, the current one goes on. Once nobody is left in it,
    the auction waits for the auctioneer to choose another.

    `expected_player_id` is the player the auctioneer's page is showing. If it is
    out of date, nothing happens, so a double click can't skip anyone.
    """
    with db.transaction() as cur:
        auction = _auction(cur)
        if auction["player_id"] != expected_player_id:
            return False, "The auction has already moved on."
        if auction["state"] in OPEN:
            return False, "Finish this player first."
        if cur.execute("SELECT COUNT(*) FROM teams;").fetchone()[0] < 2:
            return False, "Add at least 2 teams first."
        chosen = position or auction["position"]
        places = next((places for name, _, _, places in db.GROUPS if name == chosen), None)
        if places is None:
            return False, "Choose a position first."
        rows = cur.execute(
            f"SELECT id, name FROM players WHERE status = 'waiting' AND position IN ({', '.join('?' * len(places))});",
            places,
        ).fetchall()
        if not rows and (position or auction["player_id"] is None):
            return False, f"No {chosen.lower()} is waiting. Choose another position."
        row = random.choice(rows) if rows else None  # every waiting player is equally likely
        cur.execute("DELETE FROM passes;")
        cur.execute(
            "UPDATE auction SET player_id = ?, position = ? WHERE id = 1;",
            (row["id"] if row else None, chosen if row else None),
        )
        _set(cur, "ready" if row else "idle")
    return True, f"{row['name']} is next." if row else f"That was the last {chosen.lower()}."


def start_round() -> Result:
    """Bring unsold players back once everyone has been shown."""
    with db.transaction() as cur:
        if _auction(cur)["state"] in OPEN:
            return False, "Finish this player first."
        counts = _counts(cur)
        if counts["waiting"]:
            return False, "Some players haven't been shown yet."
        if not counts["unsold"]:
            return False, "There are no unsold players."
        cur.execute("UPDATE players SET status = 'waiting' WHERE status = 'unsold';")
        cur.execute("UPDATE auction SET round = round + 1, player_id = NULL, position = NULL WHERE id = 1;")
        _set(cur, "idle")
    return True, "New round. Unsold players are back."


def reset() -> Result:
    """Undo the whole auction, for example after a practice run. People and teams stay."""
    with db.transaction() as cur:
        cur.execute("DELETE FROM bids;")
        cur.execute("DELETE FROM passes;")
        cur.execute("UPDATE auction SET player_id = NULL, position = NULL, round = 1 WHERE id = 1;")
        cur.execute(
            """
            UPDATE players SET status = 'waiting', team_id = NULL, price = 0, sold_at = NULL
            WHERE status IN ('sold', 'unsold');
            """
        )
        cur.execute("UPDATE teams SET purse = (SELECT purse FROM settings);")
        _set(cur, "idle")
    return True, "The auction is back at the beginning."


# --- What the pages show ---


def _counts(cur: sqlite3.Cursor) -> dict[str, int]:
    counts = {"waiting": 0, "sold": 0, "unsold": 0}
    # [Concept: SQLite] GROUP BY with COUNT
    for row in cur.execute(
        "SELECT status, COUNT(*) AS n FROM players WHERE status != 'captain' GROUP BY status;"
    ):
        counts[row["status"]] = row["n"]
    counts["total"] = sum(counts.values())
    return counts


def _player_view(row: sqlite3.Row) -> dict[str, Any]:
    """Pick what the public may see about a player."""
    keeper = row["position"] == "Goalkeeper"
    stats = [["Matches", row["matches"]]]
    stats += (
        [["Clean sheets", row["clean_sheets"]], ["Saves", row["saves"]]]
        if keeper
        else [["Goals", row["goals"]], ["Assists", row["assists"]]]
    )
    view = {k: row[k] for k in ("id", "name", "position", "college", "jersey", "photo", "base_price")}
    return {**view, "code": db.POSITIONS[row["position"]], "stats": stats if any(value for _, value in stats) else []}


def _build(cur: sqlite3.Cursor) -> dict[str, Any]:
    """Read everything the live pages need, apart from the ticking clock."""
    auction, rules = _auction(cur), _settings(cur)
    player = cur.execute("SELECT * FROM players WHERE id = ?;", (auction["player_id"],)).fetchone()
    last = _last_bid(cur, auction["player_id"])
    price = last["amount"] if last else None
    next_bid = None
    if player is not None and auction["state"] in OPEN:
        next_bid = price + step(price) if last else first_bid(player["base_price"])
    # Who already has whom, and who can still be bought, for the lineup guide
    has = {
        (r["team_id"], r["position"]): r["n"]
        for r in cur.execute("SELECT team_id, position, COUNT(*) AS n FROM players GROUP BY team_id, position;")
    }
    teams = []
    for t in cur.execute(
        "SELECT *, (SELECT COUNT(*) FROM players WHERE team_id = teams.id) AS size FROM teams ORDER BY id;"
    ):
        team = {k: t[k] for k in ("id", "name", "colour", "logo", "purse", "size")}
        team["max_bid"] = max_bid(t["purse"], t["size"], rules["min_squad"], rules["max_squad"], rules["base_price"])
        team["has"] = [sum(has.get((t["id"], p), 0) for p in places) for _, _, _, places in db.GROUPS]
        team["full"] = t["size"] >= rules["max_squad"]
        teams.append(team)
    # How many are still to come in each position, without the player being shown
    left = {
        r["position"]: r["n"]
        for r in cur.execute(
            "SELECT position, COUNT(*) AS n FROM players WHERE status = 'waiting' AND id IS NOT ? GROUP BY position;",
            (auction["player_id"],),
        )
    }
    sold = "SELECT id, name, team_id, price FROM players WHERE status = 'sold' ORDER BY sold_at DESC, id DESC LIMIT 5;"
    return {
        "version": auction["version"],
        "tournament": rules["name"],
        "state": auction["state"],
        "round": auction["round"],
        "player": _player_view(player) if player else None,
        "price": price,
        "leader_id": last["team_id"] if last else None,
        "next_bid": next_bid,
        "bid_after": next_bid + step(next_bid) if next_bid else None,
        "min_squad": rules["min_squad"],
        "lineup": [
            {"name": name, "need": need, "positions": places, "left": sum(has.get((None, p), 0) for p in places)}
            for name, _, need, places in db.GROUPS
        ],
        "total_ms": _full_time(cur, auction["player_id"]) * 1000,
        "ends_at": auction["ends_at"],
        "paused_ms": auction["paused_ms"],
        "counts": _counts(cur),
        "teams": teams,
        "passes": [r["team_id"] for r in cur.execute("SELECT team_id FROM passes WHERE player_id = ?;", (auction["player_id"],))],
        "position": auction["position"],
        "positions": [
            {"name": name, "code": code, "waiting": sum(left.get(p, 0) for p in places)}
            for name, code, _, places in db.GROUPS if any(p in left for p in places)
        ],
        "just_sold": [dict(r) for r in cur.execute(sold)],
    }


def forget_cache() -> None:
    """Drop the stored copy of the live state."""
    with _cache_lock:
        _cache.clear()


def state(now: Optional[float] = None) -> dict[str, Any]:
    """Return everything the live pages show.

    One bid makes every page ask at the same moment, so the answer is built once
    per version and reused. Only the time left is worked out for each request.
    """
    with _cache_lock:
        if _cache.get("key") != (db.DB_PATH, db.version()):
            conn = db.get_conn()
            try:
                conn.execute("BEGIN;")  # one consistent view across all the queries
                body = _build(conn.cursor())
                conn.execute("COMMIT;")
            finally:
                conn.close()
            _cache.update(key=(db.DB_PATH, body["version"]), body=body)
        view = dict(_cache["body"])
    ends_at, paused_ms = view.pop("ends_at"), view.pop("paused_ms")
    view["remaining_ms"] = {
        "ready": view["total_ms"],
        "paused": paused_ms,
        "running": max(0, round(((ends_at or 0) - _clock(now)) * 1000)),
    }.get(view["state"], 0)
    return view


# --- Command-line auction ---


@login_required
@admin_only
@log_action
def start_auction() -> None:
    """Run the auction from the terminal. The website shows every change live."""
    actions = {
        "s": start_timer, "p": pause_timer, "c": resume_timer, "r": restart_timer,
        "z": undo_bid, "d": sell, "u": mark_unsold, "x": undo_sale,
    }
    print("\n=== Player auction ===")
    # [Concept: Loops] while True loop with break and continue
    while True:
        view = state()
        player = view["player"]
        names = {t["id"]: t["name"] for t in view["teams"]}
        if player:
            leader = names.get(view["leader_id"], "no bids yet")
            print(f"\n{player['name']} ({player['position']}), base price {player['base_price']}")
            print(f"{view['state']}, {view['remaining_ms'] / 1000:.0f}s left. Price {view['price'] or '-'}: {leader}")
        else:
            print(f"\nNobody is up. {view['counts']['waiting']} waiting, {view['counts']['unsold']} unsold.")
        print("n next, s start, p pause, c continue, r restart timer, b bid for a team,")
        choice = input("z undo bid, d sold, u unsold, x undo result, o new round, Enter refresh, q quit: ").strip().lower()

        # [Concept: Transfer] break, continue and pass
        if choice == "q":
            break
        elif choice == "":
            continue
        elif choice == "n":
            current = next((p for p in view["positions"] if p["name"] == view["position"]), None)
            code = ""
            if current is None and view["positions"]:
                print("  ".join(f"{p['code']} ({p['waiting']})" for p in view["positions"]))
                code = input("Position: ").strip().upper()
            names_by_code = {p["code"]: p["name"] for p in view["positions"]}
            print(show_next(player["id"] if player else None, names_by_code.get(code))[1])
        elif choice == "o":
            print(start_round()[1])
        elif choice == "b" and player:
            for team_id, name in names.items():
                print(f"  [{team_id}] {name}")
            try:
                team_id = int(input("Team number: "))
            except ValueError:
                print("Enter one of the team numbers.")
                continue
            accepted, message = place_bid(team_id, player["id"], view["next_bid"] or 0)
            print(message)
            if accepted:
                log_bid(view["next_bid"], player=player["name"], team=names[team_id])
        elif choice in actions and player:
            print(actions[choice](player["id"])[1])
        else:
            pass
