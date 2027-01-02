"""Tournament settings: name, money, squad sizes and timer lengths."""

from datetime import date
from typing import Any

import auction
import db

LIMITS: dict[str, tuple[str, int, int]] = {
    "purse": ("Budget", 1, 1_000_000_000),
    "min_squad": ("Smallest squad", 1, 50),
    "max_squad": ("Largest squad", 1, 50),
    "base_price": ("Base price", 1, 1_000_000_000),
    "first_seconds": ("Time for the first bid", 3, 600),
    "bid_seconds": ("Time after each bid", 3, 600),
}
LOCKED = ("purse", "min_squad", "max_squad", "base_price")


def get() -> dict[str, Any]:
    """Return all settings as a dictionary."""
    row = db.query("SELECT * FROM settings WHERE id = 1;")[0]
    row.pop("id")
    return row


def save(values: dict[str, Any]) -> list[str]:
    """Check and store the given settings.

    Returns:
        list[str]: What is wrong. Empty when the settings were saved.
    """
    errors: list[str] = []
    with db.transaction() as cur:
        old = dict(cur.execute("SELECT * FROM settings WHERE id = 1;").fetchone())
        new = dict(old)
        for key in ("name", "venue", "event_date"):
            if key in values:
                new[key] = str(values[key]).strip()[:80]
        for key, (label, low, high) in LIMITS.items():
            if key not in values:
                continue
            try:
                new[key] = int(str(values[key]).strip())
            except ValueError:
                errors.append(f"{label} must be a whole number.")
                continue
            if not low <= new[key] <= high:
                errors.append(f"{label} must be between {low:,} and {high:,}.")

        if not new["name"]:
            errors.append("Give the tournament a name.")
        if new["event_date"]:
            try:
                date.fromisoformat(new["event_date"])
            except ValueError:
                errors.append("Choose a valid date.")
        if not errors:
            if new["max_squad"] < new["min_squad"]:
                errors.append("The largest squad can't be smaller than the smallest squad.")
            elif new["purse"] < auction.first_bid(new["base_price"]) * (new["min_squad"] - 1):
                errors.append("The budget is too small to fill the smallest squad, even with single bids.")
        if db.auction_started(cur) and any(new[k] != old[k] for k in LOCKED):
            errors.append("Budget, squad sizes and base price can't change once the auction has started.")
        if errors:
            return errors

        columns = [k for k in new if k != "id"]
        cur.execute(
            f"UPDATE settings SET {', '.join(c + ' = ?' for c in columns)} WHERE id = 1;",
            tuple(new[c] for c in columns),
        )
        if new["purse"] != old["purse"]:
            cur.execute("UPDATE teams SET purse = ?;", (new["purse"],))
        if new["base_price"] != old["base_price"]:
            cur.execute(
                "UPDATE players SET base_price = ? WHERE base_price = ?;", (new["base_price"], old["base_price"])
            )
        db.touch(cur)
    return []
