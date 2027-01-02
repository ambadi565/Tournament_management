import io

from werkzeug.datastructures import FileStorage

import auth
import db
import players
import settings
import teams
import uploads

CAPTAIN = {"name": "Nadia Rahman", "position": "Central midfielder"}


def test_new_team_has_its_captain_and_full_budget(league):
    team = teams.all_teams()[0]
    assert (team["name"], team["size"], team["purse"], team["captain"]) == ("Harbour Hawks", 1, 10000, "Captain A")
    assert auth.check_login("captain-a", "secret-pass")["team_id"] == league["A"]
    assert teams.squad(league["A"])[0]["status"] == "captain"
    assert "Captain A" not in [p["name"] for p in players.all_players("waiting")]


def test_failed_team_leaves_nothing_behind(league):
    team_id, message = teams.create("River Kings", "#0f766e", CAPTAIN, "captain-a", "secret-pass")
    assert team_id is None and "username" in message.lower()
    assert len(teams.all_teams()) == 2
    assert not [p for p in players.all_players() if p["name"] == "Nadia Rahman"]


def test_team_checks(league):
    assert teams.create("harbour hawks", "#0f766e", CAPTAIN, "c", "secret-pass")[0] is None
    assert teams.create("New", "#1d4ed8", CAPTAIN, "c", "secret-pass")[0] is None  # colour in use
    assert teams.create("New", "red;}", CAPTAIN, "c", "secret-pass")[0] is None
    assert teams.create("New", "#0f766e", {"name": "", "position": "Forward"}, "c", "secret-pass")[0] is None
    assert teams.create("New", "#0f766e", CAPTAIN, "c", "123")[0] is None


def test_update_team_and_captain_password(league):
    ok, message = teams.update(
        league["A"], "Harbour City", "#0f766e", {"name": "Nadia Rahman", "position": "Forward"}, "nadia", "brand-new"
    )
    assert ok, message
    assert teams.all_teams()[0]["captain"] == "Nadia Rahman"
    assert auth.check_login("nadia", "brand-new")
    ok, _ = teams.update(league["A"], "Harbour City", "#0f766e", CAPTAIN, "nadia", "")
    assert ok and auth.check_login("nadia", "brand-new")


def test_player_checks():
    assert players.add({"name": "A", "position": "goalkeeper"})[0]
    assert players.add({"name": "B", "position": "GK"})[0]
    assert players.add({"name": "C", "position": "Bowler"})[0] is None
    assert players.add({"name": "C", "position": "Defender"})[0] is None  # which kind of defender?
    assert players.add({"name": "", "position": "Forward"})[0] is None
    assert players.add({"name": "D", "position": "Forward", "goals": "-1"})[0] is None
    assert players.add({"name": "E", "position": "Forward", "base_price": "0"})[0] is None
    assert players.all_players()[0]["base_price"] == 200


def test_csv_from_excel():
    text = (
        "\ufeffName,POSITION,College,Jersey,Base Price,Goals\r\n"
        "Arjun Nair,Forward,St Mary's,9,300,12\r\n"
        ",,,,,\r\n"
        "Bad Row,Bowler,,,,\r\n"
        "Vishnu Raj,goalkeeper,,,,\r\n"
        "Arjun Nair,Forward,St Mary's,9,300,12\r\n"
    )
    added, _, problems = players.import_csv(text)
    assert added == 2
    assert problems == [
        "Row 4: position must be one of GK, RB, CB, LB, CDM, CM, CAM, RW, LW, CF",
        "Row 6: Arjun Nair is already in the list",
    ]
    first, second = players.all_players()
    assert (first["base_price"], first["goals"], first["jersey"]) == (300, 12, 9)
    assert (second["position"], second["base_price"]) == ("Goalkeeper", 200)


def test_csv_other_shapes():
    assert players.import_csv("name;position\nA;Forward\n") == (1, 0, [])
    assert players.import_csv("player,role\nB,Forward\n")[0] == 0
    assert players.import_csv("")[0] == 0


def _file(content, name="a.png"):
    return FileStorage(io.BytesIO(content), filename=name)


def test_images(fresh_db):
    name = uploads.save_image(_file(b"\x89PNG\r\n\x1a\n" + b"0" * 20, "../../evil.png"), "logo")
    assert name.endswith(".png") and "evil" not in name
    assert (fresh_db / "uploads" / name).exists()
    assert uploads.save_image(_file(b"<svg onload=alert(1)>"), "logo") is None
    assert uploads.save_image(_file(b"\xff\xd8\xff" + b"0" * (uploads.MAX_BYTES + 1), "a.jpg"), "photo") is None


def test_no_deleting_once_started(league):
    sold = league["players"][0]
    with db.transaction() as cur:
        cur.execute("UPDATE players SET status = 'sold', team_id = ?, price = 200 WHERE id = ?", (league["A"], sold))
    assert not teams.delete(league["B"])[0]
    assert not players.delete(sold)[0]
    assert players.delete(league["players"][1])[0]
    assert settings.save({"purse": 5000})
    assert settings.save({"bid_seconds": 20}) == []


def test_delete_team_before_the_start(league):
    assert teams.delete(league["B"])[0]
    assert [t["name"] for t in teams.all_teams()] == ["Harbour Hawks"]
    assert auth.check_login("captain-b", "secret-pass") is None


def test_budget_change_reaches_teams(league):
    assert settings.save({"purse": 5000, "base_price": 100}) == []
    assert {t["purse"] for t in teams.all_teams()} == {5000}
    assert {p["base_price"] for p in players.all_players("waiting")} == {100}
