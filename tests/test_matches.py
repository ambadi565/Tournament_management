import json

import db
import matches
import reports
import standings
import teams


def six_teams():
    names = ["River", "Hill", "Coast", "Valley", "Metro", "Harbour"]
    for name, colour in zip(names, teams.COLOURS):
        assert teams.create(name, colour, {"name": name, "position": "Forward"}, name, "secret-pass")[0]


def test_fixtures():
    assert not matches.generate()[0]
    six_teams()
    assert matches.generate()[0]
    fixtures = matches.all_matches()
    assert len(fixtures) == 15
    assert len({frozenset((m["team1_id"], m["team2_id"])) for m in fixtures}) == 15
    for day in {m["match_date"] for m in fixtures}:
        playing = [t for m in fixtures if m["match_date"] == day for t in (m["team1_id"], m["team2_id"])]
        assert len(playing) == len(set(playing)) == 6
    assert matches.generate()[0]
    assert len(matches.all_matches()) == 15  # replaced, not doubled


def test_odd_number_of_teams(league):
    teams.create("Third", "#0f766e", {"name": "T", "position": "Forward"}, "third", "secret-pass")
    assert matches.generate()[0]
    assert len(matches.all_matches()) == 3


def test_scores(league):
    matches.generate()
    m = matches.all_matches()[0]["id"]
    assert not matches.set_score(m, -1, 0)[0]
    assert not matches.set_score(m, 1000, 0)[0]
    assert not matches.set_score(999, 1, 0)[0]
    assert matches.set_score(m, 2, 0)[0]
    assert matches.set_score(m, 3, 0)[0]
    assert matches.all_matches()[0]["score1"] == 3
    assert not matches.generate()[0]
    assert matches.clear_score(m)[0]
    assert matches.generate()[0]
    m = matches.all_matches()[0]["id"]
    assert matches.set_date(m, "2027-02-01")[0]
    assert not matches.set_date(m, "soon")[0]


def test_table_order():
    six_teams()
    ids = {t["name"]: t["id"] for t in teams.all_teams()}
    results = [("River", 3, "Valley", 1), ("Coast", 1, "Hill", 0), ("Harbour", 1, "Hill", 1), ("River", 2, "Coast", 0),
               ("Harbour", 2, "Metro", 1)]
    with db.transaction() as cur:
        for a, x, b, y in results:
            cur.execute(
                "INSERT INTO matches (team1_id, team2_id, match_date, score1, score2, played) VALUES (?,?,?,?,?,1)",
                (ids[a], ids[b], "2027-01-30", x, y),
            )
        cur.execute(
            "INSERT INTO matches (team1_id, team2_id, match_date) VALUES (?,?,?)", (ids["Metro"], ids["Hill"], "2027-02-01")
        )
    table = [(r["team"], r["played"], r["won"], r["drawn"], r["lost"], r["gf"], r["ga"], r["gd"], r["points"])
             for r in standings.table()]
    assert table == [
        ("River", 2, 2, 0, 0, 5, 1, 4, 6),
        ("Harbour", 2, 1, 1, 0, 3, 2, 1, 4),
        ("Coast", 2, 1, 0, 1, 1, 2, -1, 3),
        ("Hill", 2, 0, 1, 1, 1, 2, -1, 1),
        ("Metro", 1, 0, 0, 1, 1, 2, -1, 0),
        ("Valley", 1, 0, 0, 1, 1, 3, -2, 0),
    ]


def test_reports(league, fresh_db):
    with db.transaction() as cur:
        cur.execute("UPDATE players SET name = '=HYPERLINK(1)' WHERE status = 'captain' AND team_id = ?", (league["A"],))
    data = json.load(open(reports.export_json(), encoding="utf-8"))
    assert data["teams"][0]["name"] == "Harbour Hawks" and "hash" not in json.dumps(data)
    squads = open(reports.export_squads(), encoding="utf-8-sig").read()
    assert "Harbour Hawks" in squads and "'=HYPERLINK" in squads
    assert open(reports.export_table(), encoding="utf-8-sig").readline().startswith("Team,Played,Won,Drawn,Lost")
