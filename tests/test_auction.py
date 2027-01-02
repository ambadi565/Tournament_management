import threading
import time

import pytest

import auction
import db
import settings
import teams


@pytest.fixture
def lot(league):
    """The first player is on stage and the timer has not started."""
    assert auction.show_next(None, "Attacker")[0]
    return league["A"], league["B"], league["players"][0]


def ok(result):
    assert result[0], result[1]


def refused(result, words=""):
    assert not result[0]
    assert words.lower() in result[1].lower()


def purse(team_id):
    return next(t["purse"] for t in teams.all_teams() if t["id"] == team_id)


def test_steps_and_limits():
    assert [auction.step(a) for a in (100, 199, 200, 399, 400, 599, 600, 799, 800, 3000)] == [20, 20, 40, 40, 60, 60, 80, 80, 100, 100]
    assert auction.first_bid(100) == 120
    assert auction.max_bid(10000, 1, 8, 15, 200) == 8560
    assert auction.max_bid(5000, 15, 8, 15, 200) == 0
    assert auction.max_bid(5000, 7, 8, 15, 200) == 5000
    assert auction.max_bid(100, 1, 8, 15, 200) == 0


def test_one_player_from_start_to_sold(lot):
    a, b, p = lot
    refused(auction.place_bid(a, p, 240, now=90), "wait for the auctioneer")
    ok(auction.start_timer(p, now=99))
    assert auction.state(now=99)["remaining_ms"] == 30000  # first bid: 30 seconds
    ok(auction.place_bid(a, p, 240, now=100))
    assert auction.state(now=100)["remaining_ms"] == 15000  # straight to 15
    refused(auction.place_bid(a, p, 280, now=101), "already have")  # double tap
    refused(auction.place_bid(b, p, 240, now=101), "someone bid first")
    ok(auction.place_bid(b, p, 280, now=110))
    assert auction.state(now=110)["remaining_ms"] == 15000

    ok(auction.pause_timer(p, now=114))
    assert auction.state(now=500)["remaining_ms"] == 11000
    refused(auction.place_bid(a, p, 320, now=500), "paused")
    refused(auction.sell(p, now=500))
    ok(auction.resume_timer(p, now=600))
    refused(auction.sell(p, now=610.9), "timer")
    refused(auction.place_bid(a, p, 320, now=611), "time is up")
    refused(auction.pause_timer(p, now=611))
    refused(auction.mark_unsold(p, now=611))
    ok(auction.sell(p, now=611))
    refused(auction.sell(p, now=611))  # double click
    assert purse(b) == 9720
    assert [x["name"] for x in teams.squad(b)] == ["Captain B", "Arjun Nair"]


def test_first_bid_after_long_wait_shortens_or_extends_to_15(lot):
    a, _, p = lot
    ok(auction.start_timer(p, now=0))
    ok(auction.place_bid(a, p, 240, now=29.9))
    assert auction.state(now=29.9)["remaining_ms"] == 15000


def test_wrong_prices(lot):
    a, _, p = lot
    ok(auction.start_timer(p, now=0))
    for amount in (100, 200, 280, 0, -240):
        refused(auction.place_bid(a, p, amount, now=1), "check the new price")
    refused(auction.place_bid(999, p, 240, now=1))


def test_no_bids_means_unsold_only(lot):
    _, _, p = lot
    refused(auction.mark_unsold(p, now=0))
    ok(auction.start_timer(p, now=0))
    refused(auction.mark_unsold(p, now=29))
    refused(auction.sell(p, now=30))
    ok(auction.mark_unsold(p, now=30))
    assert auction.state(now=30)["state"] == "unsold"


def test_only_one_of_many_equal_bids_wins(league):
    ids = [league["A"], league["B"]]
    for name, colour in (("C", "#0f766e"), ("D", "#b8430a"), ("E", "#8a5a00"), ("F", "#b0125b")):
        ids.append(teams.create(name, colour, {"name": name, "position": "Centre forward"}, name, "secret-pass")[0])
    ok(auction.show_next(None, "Attacker"))
    p = league["players"][0]
    ok(auction.start_timer(p))
    gate, results = threading.Barrier(6), []

    def bid(team_id):
        gate.wait()
        results.append(auction.place_bid(team_id, p, 240))

    threads = [threading.Thread(target=bid, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(r[0] for r in results) == [False] * 5 + [True]
    assert auction.state()["price"] == 240


def test_state_survives_a_restart(lot):
    a, _, p = lot
    ok(auction.start_timer(p, now=0))
    ok(auction.place_bid(a, p, 240, now=1))
    ok(auction.pause_timer(p, now=5))
    before = auction.state(now=6)
    auction.forget_cache()
    db.init_db()  # what the site does when it starts
    assert auction.state(now=6) == before
    assert (before["price"], before["leader_id"], before["remaining_ms"]) == (240, a, 11000)


def test_undo_bid(lot):
    a, b, p = lot
    ok(auction.start_timer(p, now=0))
    refused(auction.undo_bid(p, now=1))
    ok(auction.place_bid(a, p, 240, now=1))
    ok(auction.place_bid(b, p, 280, now=2))
    ok(auction.undo_bid(p, now=10))
    s = auction.state(now=10)
    assert (s["price"], s["leader_id"], s["next_bid"], s["remaining_ms"]) == (240, a, 280, 15000)
    ok(auction.pause_timer(p, now=11))
    ok(auction.undo_bid(p, now=12))
    s = auction.state(now=99)
    assert (s["leader_id"], s["next_bid"], s["state"], s["remaining_ms"]) == (None, 240, "paused", 30000)


def test_undo_sale(lot):
    a, _, p = lot
    ok(auction.start_timer(p, now=0))
    ok(auction.place_bid(a, p, 240, now=1))
    ok(auction.sell(p, now=16))
    assert purse(a) == 9760
    ok(auction.undo_sale(p, now=17))
    s = auction.state(now=17)
    assert purse(a) == 10000 and s["leader_id"] == a
    assert (s["state"], s["remaining_ms"]) == ("paused", 15000)
    refused(auction.undo_sale(p, now=17))


def test_undo_unsold(lot):
    _, _, p = lot
    ok(auction.start_timer(p, now=0))
    ok(auction.mark_unsold(p, now=30))
    ok(auction.undo_sale(p, now=31))
    assert auction.state(now=31)["state"] == "ready"


def test_next_player_only_moves_once(lot, league):
    _, _, p = lot
    refused(auction.show_next(p))  # still being auctioned
    ok(auction.start_timer(p, now=0))
    refused(auction.show_next(p))
    ok(auction.mark_unsold(p, now=30))
    ok(auction.show_next(p, "Goalkeeper"))
    refused(auction.show_next(p, "Goalkeeper"))  # second click
    assert auction.state()["player"]["id"] == league["players"][1]
    refused(auction.start_timer(p))  # an old tab


def test_rounds(lot, league):
    a, _, _ = lot
    for index, p in enumerate(league["players"]):
        ok(auction.start_timer(p, now=0))
        if index == 0:
            ok(auction.place_bid(a, p, 240, now=1))
            ok(auction.sell(p, now=20))
        else:
            ok(auction.mark_unsold(p, now=40))
        if index < 2:
            refused(auction.start_round())
        following = ["Goalkeeper", "Midfielder", None][index]
        ok(auction.show_next(p, following))
    s = auction.state()
    assert s["player"] is None and s["counts"] == {"waiting": 0, "sold": 1, "unsold": 2, "total": 3}
    ok(auction.start_round())
    refused(auction.start_round())
    s = auction.state()
    assert s["round"] == 2 and s["counts"]["waiting"] == 2
    ok(auction.show_next(None, "Goalkeeper"))
    assert auction.state()["player"]["id"] == league["players"][1]


def test_budget_protects_the_rest_of_the_squad(lot):
    a, _, p = lot
    with db.transaction() as cur:
        cur.execute("UPDATE teams SET purse = 1679 WHERE id = ?", (a,))
        db.touch(cur)
    ok(auction.start_timer(p, now=0))
    refused(auction.place_bid(a, p, 240, now=1), "most you can bid")
    with db.transaction() as cur:
        cur.execute("UPDATE teams SET purse = 1680 WHERE id = ?", (a,))
        db.touch(cur)
    ok(auction.place_bid(a, p, 240, now=1))


def test_saying_no(lot):
    a, b, p = lot
    ok(auction.start_timer(p, now=0))
    ok(auction.say_no(a, p))
    ok(auction.say_no(a, p))
    assert auction.state(now=1)["passes"] == [a]
    ok(auction.place_bid(a, p, 240, now=1))
    assert auction.state(now=1)["passes"] == []
    refused(auction.say_no(a, p))


def test_needs_two_teams_and_a_player():
    refused(auction.show_next(None), "2 teams")


def test_changed_timer_lengths(lot):
    a, _, p = lot
    assert settings.save({"first_seconds": 40, "bid_seconds": 10}) == []
    ok(auction.start_timer(p, now=0))
    assert auction.state(now=0)["remaining_ms"] == 40000
    ok(auction.place_bid(a, p, 240, now=1))
    assert auction.state(now=1)["remaining_ms"] == 10000


def test_reset_keeps_people(lot, league):
    a, _, p = lot
    ok(auction.start_timer(p, now=0))
    ok(auction.place_bid(a, p, 240, now=1))
    ok(auction.sell(p, now=20))
    version = db.version()
    ok(auction.reset())
    s = auction.state()
    assert s["state"] == "idle" and s["counts"]["waiting"] == 3 and purse(a) == 10000
    assert db.version() > version
    assert settings.save({"purse": 9000}) == []


def test_waiting_page_wakes_at_once(lot):
    _, _, p = lot
    known, woke = db.version(), []
    thread = threading.Thread(target=lambda: woke.append((db.wait_for_change(known, 5), time.monotonic())))
    thread.start()
    time.sleep(0.2)
    pressed = time.monotonic()
    ok(auction.start_timer(p))
    thread.join()
    assert woke[0][0] and woke[0][1] - pressed < 0.2
    assert db.wait_for_change(db.version(), 0.1) is False



def test_price_ladder_and_a_squad_can_always_be_filled(league):
    """Base price 100, budget 2,000, squads of 6: the site owner's own settings."""
    price, ladder = auction.first_bid(100), []
    while price <= 1000:
        ladder.append(price)
        price += auction.step(price)
    assert ladder == [120, 140, 160, 180, 200, 240, 280, 320, 360, 400, 460, 520, 580, 640, 720, 800, 900, 1000]
    # A team that always spends the most it may can still buy its last player.
    purse_left = 2000
    for size in range(1, 6):
        limit = auction.max_bid(purse_left, size, 6, 7, 100)
        assert limit >= auction.first_bid(100)
        purse_left -= limit
    assert purse_left == 0


def test_captains_see_the_price_after_theirs(lot):
    a, _, p = lot
    s = auction.state()
    assert (s["next_bid"], s["bid_after"], s["min_squad"]) == (240, 280, 8)
    ok(auction.start_timer(p, now=0))
    ok(auction.place_bid(a, p, s["next_bid"], now=1))
    assert auction.state(now=1)["next_bid"] == s["bid_after"]  # what we promised is what happens
    ok(auction.sell(p, now=99))
    assert auction.state(now=99)["bid_after"] is None


def test_lineup_guide(lot):
    a, b, p = lot  # both captains are centre backs; a forward is on stage
    assert sorted(x for g in db.GROUPS for x in g[3]) == sorted(db.POSITIONS)  # every position has a place
    assert sum(g[2] for g in db.GROUPS) == 6
    s = auction.state()
    assert [(g["need"], g["left"]) for g in s["lineup"]] == [(1, 1), (2, 0), (2, 1), (1, 1)]
    assert [t["has"] for t in s["teams"]] == [[0, 1, 0, 0], [0, 1, 0, 0]]
    ok(auction.start_timer(p, now=0))
    ok(auction.place_bid(b, p, 240, now=1))
    ok(auction.sell(p, now=99))
    s = auction.state(now=99)
    assert [t["has"] for t in s["teams"]] == [[0, 1, 0, 0], [0, 1, 0, 1]]
    assert s["lineup"][3]["left"] == 0
    ok(auction.undo_sale(p))
    assert auction.state()["teams"][1]["has"] == [0, 1, 0, 0]
