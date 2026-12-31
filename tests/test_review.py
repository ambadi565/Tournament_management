"""Problems found by the review before the first real use."""

import threading
import time

import api
import app as site
import auction
import auth
import players


def lead(league, *bids):
    """Start the first player and place bids as (team, amount)."""
    player = league["players"][0]
    auction.show_next(None, "Centre forward")
    auction.start_timer(player)
    for team, amount in bids:
        assert auction.place_bid(league[team], player, amount)[0]
    return player


def test_undo_never_removes_a_bid_the_manager_has_not_seen(league):
    player = lead(league, ("A", 200), ("B", 300))
    done, _ = auction.undo_bid(player, amount=200)
    assert not done and auction.state()["price"] == 300
    assert auction.undo_bid(player, amount=300)[0] and auction.state()["price"] == 200


def test_undo_button_must_say_which_bid(league, web):
    player = lead(league, ("A", 200))
    boss = web("boss")
    assert boss.post("/api/manager/undo", json={"player_id": player}).status_code == 400
    assert boss.post("/api/manager/undo", json={"player_id": player, "amount": 200}).status_code == 200


def test_new_password_logs_out_other_devices(web):
    phone = web("captain-A")
    assert phone.get("/bid").status_code == 200
    assert auth.set_password("captain-A", "brand-new-pass")
    assert phone.get("/bid").status_code == 302
    assert phone.post("/api/bid", json={"player_id": 1, "amount": 200}).status_code == 401


def test_too_many_visitors_leave_room_for_captains(web, monkeypatch):
    monkeypatch.setattr(api, "VISITOR_SLOTS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(api, "WAIT_SECONDS", 0.6)
    version = auction.state()["version"]
    took = {}

    def ask(name, client):
        started = time.monotonic()
        assert client.get(f"/api/state?v={version}&wait=1").status_code == 204
        took[name] = time.monotonic() - started

    clients = {"first": web(), "second": web(), "captain": web("captain-A")}
    threads = [threading.Thread(target=ask, args=pair) for pair in clients.items()]
    for thread in threads:
        thread.start()
        time.sleep(0.1)
    for thread in threads:
        thread.join()
    assert took["first"] > 0.5 and took["captain"] > 0.5 and took["second"] < 0.4


def test_csv_accepts_numbers_as_spreadsheets_write_them(fresh_db):
    added, problems = players.import_csv('name,position,base_price,jersey\nAsha,Forward,"1,000",7.0\nBinu,Forward,2.5,1\n')
    assert added == 1 and len(problems) == 1
    row = players.all_players()[0]
    assert (row["base_price"], row["jersey"]) == (1000, 7)


def test_broken_csv_is_explained(fresh_db):
    added, problems = players.import_csv('name,position\n"Asha,Forward\n' + "x" * 200_000)
    assert added == 0 and problems


def test_qr_is_left_out_when_no_network_address_is_known(web, monkeypatch):
    monkeypatch.setattr(site, "lan_ip", lambda: "127.0.0.1")
    page = web().get("/screen", base_url="http://localhost:8000").get_data(as_text=True)
    assert 'data-address=""' in page
