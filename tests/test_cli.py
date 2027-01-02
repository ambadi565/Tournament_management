"""The terminal menu and the sample data."""

import re

import auth
import players
import teams


def run(monkeypatch, answers):
    """Run the menu with these typed answers, then exit."""
    import main

    typed = iter([*answers, "0"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(typed))
    main.main()


def test_every_read_only_choice_works(monkeypatch, capsys, league):
    run(monkeypatch, ["5", "6", "9", "wrong"])
    out = capsys.readouterr().out
    assert "Harbour Hawks" in out and "No fixtures yet" in out and "Pts" in out
    assert "choose a number" in out


def test_manager_makes_fixtures_and_exports(monkeypatch, capsys, league, fresh_db):
    auth.create_user("boss", "secret-pass", "admin")
    monkeypatch.setattr(auth, "current_user", {"name": None, "role": None})
    run(monkeypatch, ["7", "1", "boss", "secret-pass", "7", "6", "10"])
    out = capsys.readouterr().out
    assert "Harbour Hawks v Hilltop Royals" in out or "Hilltop Royals v Harbour Hawks" in out
    assert len(list((fresh_db / "exports").iterdir())) == 3


def test_seed_fills_an_empty_database_once(capsys):
    import seed

    seed.seed_data()
    out = capsys.readouterr().out
    assert len(teams.all_teams()) == 6 and len(players.all_players("waiting")) == 40
    username, password = re.search(r"(auctioneer)\s+(\w+)", out).groups()
    assert auth.check_login(username, password)
    try:
        seed.seed_data()
    except SystemExit as stopped:
        assert "nothing was added" in str(stopped)
    else:
        raise AssertionError("seeding twice should stop")
