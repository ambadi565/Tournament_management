"""The auctioneer picks a position, and its players come up in random order."""

import auction
import players


def squad_of(position, names):
    """Add players and return their ids."""
    return [players.add({"name": name, "position": position})[0] for name in names]


def pass_on(player):
    """Finish the player on stage as unsold."""
    assert auction.start_timer(player, now=0)[0] and auction.mark_unsold(player, now=99)[0]


def waiting():
    return {p["code"]: p["waiting"] for p in auction.state()["positions"]}


def play_out(position):
    """Show every player of a position. Returns the order they came in."""
    order, current = [], None
    assert auction.show_next(None, position)[0]
    while auction.state()["player"]:
        current = auction.state()["player"]["id"]
        order.append(current)
        pass_on(current)
        assert auction.show_next(current)[0]
    return order


def test_a_position_must_be_chosen_first(league):
    done, message = auction.show_next(None)
    assert not done and "position" in message.lower()
    assert not auction.show_next(None, "Bowler")[0]
    assert not auction.show_next(None, "Defender")[0]  # nobody plays there
    assert auction.state()["state"] == "idle"


def test_only_the_chosen_position_comes_up_and_everyone_once(league):
    backs = squad_of("Left back", "ABCDE")
    order = play_out("Defender")
    assert sorted(order) == backs
    s = auction.state()
    assert s["state"] == "idle" and s["position"] is None and s["counts"]["waiting"] == 3
    assert "DEF" not in waiting()
    assert auction.show_next(None, "Goalkeeper")[0]
    assert auction.state()["player"]["name"] == "Vishnu Raj"


def test_a_group_mixes_its_positions(league):
    ids = squad_of("Left back", "AB") + squad_of("Centre back", "CD") + squad_of("Right back", "E")
    assert waiting()["DEF"] == 5
    assert sorted(play_out("Defender")) == sorted(ids)
    assert auction.show_next(None, "Attacker")[0]
    s = auction.state()
    assert (s["position"], s["player"]["position"]) == ("Attacker", "Centre forward")  # still shown exactly


def test_order_is_random(league):
    squad_of("Left back", "ABCDEFGH")
    orders = set()
    for _ in range(6):
        orders.add(tuple(play_out("Defender")))
        auction.reset()
    assert len(orders) > 1  # six equal orders of eight players: practically impossible


def test_position_can_be_switched_between_players(league):
    first, _ = squad_of("Left back", "AB")
    auction.show_next(None, "Defender")
    on_stage = auction.state()["player"]["id"]
    assert not auction.show_next(on_stage, "Goalkeeper")[0]  # not while someone is open
    pass_on(on_stage)
    assert auction.show_next(on_stage, "Goalkeeper")[0]
    s = auction.state()
    assert s["position"] == "Goalkeeper" and s["player"]["code"] == "GK" and waiting()["DEF"] == 1


def test_counts_leave_out_the_player_on_stage(league):
    assert waiting() == {"GK": 1, "MID": 1, "ATT": 1}
    auction.show_next(None, "Goalkeeper")
    assert waiting() == {"MID": 1, "ATT": 1}


def test_manager_page_sends_the_position(league, web):
    boss = web("boss")
    assert boss.post("/api/manager/next", json={"player_id": None}).status_code == 409
    reply = boss.post("/api/manager/next", json={"player_id": None, "position": "Goalkeeper"})
    assert reply.json["state"]["player"]["name"] == "Vishnu Raj"
    assert boss.post("/api/manager/next", json={"player_id": None, "position": ["x"]}).status_code == 409


def test_codes_and_usual_words_are_understood(fresh_db):
    text = "name,position\nA,cf\nB,Striker\nC,Center Back\nD,centre-forward\nE,LM\n"
    assert players.import_csv(text) == (5, 0, [])
    assert [p["position"] for p in players.all_players()] == [
        "Centre forward", "Centre forward", "Centre back", "Centre forward", "Left winger",
    ]
