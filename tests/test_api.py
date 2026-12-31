import json
import threading
import time

import pytest

import auction
import db


@pytest.fixture
def open_lot(league):
    auction.show_next(None, "Centre forward")
    auction.start_timer(league["players"][0])
    return league["players"][0]


def test_captain_bids_only_for_their_own_team(web, league, open_lot):
    captain = web("captain-a")
    reply = captain.post("/api/bid", json={"player_id": open_lot, "amount": 200, "team_id": league["B"]})
    assert reply.status_code == 200
    assert reply.json["ok"] and reply.json["state"]["leader_id"] == league["A"]
    again = captain.post("/api/bid", json={"player_id": open_lot, "amount": 300})
    assert again.status_code == 409 and not again.json["ok"]
    assert again.json["state"]["price"] == 200


def test_who_may_do_what(web, league, open_lot):
    bid = {"player_id": open_lot, "amount": 200, "team_id": league["A"]}
    assert web().post("/api/bid", json=bid).status_code == 401
    assert web().post("/api/manager/sold", json=bid).status_code == 401
    assert web("captain-a").post("/api/manager/sold", json=bid).status_code == 403
    assert web("boss").post("/api/bid", json=bid).status_code == 403
    assert web("boss").post("/api/manager/bid", json=bid).status_code == 200
    assert web("boss").post("/api/manager/explode", json=bid).status_code == 404


def test_every_manager_action(web, league):
    boss, p = web("boss"), league["players"][0]

    def act(name, **extra):
        return boss.post(f"/api/manager/{name}", json={"player_id": p, **extra})

    assert boss.post("/api/manager/next", json={"player_id": None, "position": "Centre forward"}).json["state"]["state"] == "ready"
    assert act("start").json["state"]["state"] == "running"
    assert act("pause").json["state"]["state"] == "paused"
    assert act("resume").json["state"]["state"] == "running"
    assert act("bid", team_id=league["A"], amount=200).status_code == 200
    assert act("restart").status_code == 200
    assert act("undo", amount=200).json["state"]["price"] is None
    for name in ("sold", "unsold", "undo-sale", "round"):
        assert act(name).status_code == 409


@pytest.mark.parametrize("body", [{"player_id": "x", "amount": 200}, {"amount": True, "player_id": 1}, [], None, {}])
def test_nonsense_is_refused(web, open_lot, body):
    assert web("captain-a").post("/api/bid", data=json.dumps(body), content_type="application/json").status_code == 400


def test_state_is_public_but_keeps_secrets(web, open_lot):
    reply = web().get("/api/state")
    text = reply.get_data(as_text=True)
    assert reply.json["player"]["name"] == "Arjun Nair"
    assert "captain-a" not in text and "hash" not in text
    assert reply.headers["Cache-Control"] == "no-store"
    assert web().get(f"/api/state?v={reply.json['version']}").status_code == 204
    assert web().get("/api/state?v=abc").status_code == 200


def test_waiting_request_answers_when_a_bid_lands(web, league, open_lot):
    screen, version, got = web(), db.version(), []

    def wait():
        reply = screen.get(f"/api/state?v={version}&wait=1")
        got.append((time.monotonic(), reply.json["price"]))

    thread = threading.Thread(target=wait)
    thread.start()
    time.sleep(0.2)
    sent = time.monotonic()
    auction.place_bid(league["A"], open_lot, 200)
    thread.join()
    assert got[0][1] == 200 and got[0][0] - sent < 0.2


def test_removed_team_is_logged_out(web, league):
    import teams

    captain = web("captain-b")
    assert teams.delete(league["B"])[0]
    assert captain.post("/api/bid", json={"player_id": 1, "amount": 200}).status_code == 401
