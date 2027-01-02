"""The live connection: pages read the auction state here and send their actions."""

import gzip
import threading
from typing import Any, Optional

from flask import Blueprint, Response, jsonify, request

import auction
import db
from decorators import web_user

api = Blueprint("api", __name__, url_prefix="/api")

# Short enough that a page notices a dead connection within seconds.
WAIT_SECONDS: float = 5.0

# Each waiting page occupies one of the server's 120 threads (see serve.py).
# Visitors can never use them all, so captains and the auctioneer always get through.
VISITOR_SLOTS = threading.BoundedSemaphore(60)
MEMBER_SLOTS = threading.BoundedSemaphore(40)


@api.after_request
def fresh_and_small(response: Response) -> Response:
    """Stop browsers from showing an old price, and compress it.

    Every bid goes to every phone at once, so on a slow upload the size of an
    update decides how soon the last phone sees it.
    """
    response.headers["Cache-Control"] = "no-store"
    response.vary.add("Accept-Encoding")
    if len(response.data) > 500 and request.accept_encodings["gzip"]:
        response.data = gzip.compress(response.data, 6)
        response.headers["Content-Encoding"] = "gzip"
    return response


def _number(body: Any, key: str) -> Optional[int]:
    """Read a whole number from the request, or None if it isn't one."""
    value = body.get(key) if isinstance(body, dict) else None
    # [Concept: Operators] In Python True is also an int, so it is excluded by hand
    return value if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 2**60 else None


def _answer(result: tuple[bool, str]) -> tuple[Response, int]:
    """Send the outcome together with the newest state, so the sender sees it at once."""
    ok, message = result
    return jsonify(ok=ok, message=message, state=auction.state()), 200 if ok else 409


def _problem(status: int, message: str) -> tuple[Response, int]:
    return jsonify(ok=False, message=message), status


def _refuse(role: str) -> Optional[tuple[Response, int]]:
    """Return an error unless someone with this role is logged in."""
    user = web_user()
    if user is None:
        return _problem(401, "Log in again.")
    if user["role"] != role:
        return _problem(403, "Your login can't do that.")
    return None


@api.get("/state")
def state() -> Any:
    """Return the live state, or 204 when the page is already up to date.

    With wait=1 the request is held until something changes, which is how a bid
    reaches the big screen without delay.
    """
    known = request.args.get("v", type=int)
    if known is not None:
        if request.args.get("wait") == "1":
            slots = MEMBER_SLOTS if web_user() else VISITOR_SLOTS
            if slots.acquire(blocking=False):
                try:
                    changed = db.wait_for_change(known, WAIT_SECONDS)
                finally:
                    slots.release()
            else:
                changed = db.version() != known  # full: answer now, and the page asks again in a second
        else:
            changed = db.version() != known
        if not changed:
            return "", 204
    return jsonify(auction.state())


@api.post("/bid")
def bid() -> Any:
    """Place a bid for the team of the captain who is logged in."""
    refused = _refuse("captain")
    if refused:
        return refused
    body = request.get_json(silent=True)
    player_id, amount = _number(body, "player_id"), _number(body, "amount")
    if player_id is None or amount is None:
        return _problem(400, "That bid wasn't understood.")
    return _answer(auction.place_bid(web_user()["team_id"], player_id, amount))


@api.post("/no")
def no() -> Any:
    """Record that the captain's team doesn't want this player."""
    refused = _refuse("captain")
    if refused:
        return refused
    player_id = _number(request.get_json(silent=True), "player_id")
    if player_id is None:
        return _problem(400, "That wasn't understood.")
    return _answer(auction.say_no(web_user()["team_id"], player_id))


@api.post("/manager/<action>")
def manager(action: str) -> Any:
    """Carry out one of the auctioneer's buttons."""
    refused = _refuse("admin")
    if refused:
        return refused
    body = request.get_json(silent=True)
    player_id = _number(body, "player_id")

    # [Concept: match-case] One case per button
    match action:
        case "next":
            position = body.get("position") if isinstance(body, dict) else None
            return _answer(auction.show_next(player_id, position if isinstance(position, str) else None))
        case "round":
            return _answer(auction.start_round())
        case "bid":
            team_id, amount = _number(body, "team_id"), _number(body, "amount")
            if None in (player_id, team_id, amount):
                return _problem(400, "That bid wasn't understood.")
            return _answer(auction.place_bid(team_id, player_id, amount))
        case "undo":
            amount = _number(body, "amount")
            if None in (player_id, amount):
                return _problem(400, "That wasn't understood.")
            return _answer(auction.undo_bid(player_id, amount))
    buttons = {
        "start": auction.start_timer, "pause": auction.pause_timer, "resume": auction.resume_timer,
        "restart": auction.restart_timer, "sold": auction.sell,
        "unsold": auction.mark_unsold, "undo-sale": auction.undo_sale,
    }
    if action not in buttons:
        return _problem(404, "There is no such action.")
    if player_id is None:
        return _problem(400, "No player was given.")
    return _answer(buttons[action](player_id))
