import io

import auction
import players
import settings
import teams

ADMIN_PAGES = ["/setup", "/teams", "/players", "/auction", "/download/squads"]
PUBLIC_PAGES = ["/screen", "/follow", "/squads", "/matches", "/login"]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 30


def test_who_sees_what(web, league):
    boss, captain, visitor = web("boss"), web("captain-a"), web()
    extra = [f"/teams/{league['A']}", f"/players/{league['players'][0]}"]
    for page in ADMIN_PAGES + extra:
        assert boss.get(page).status_code == 200, page
        assert captain.get(page).status_code == 302, page
        assert "/login" in visitor.get(page).headers["Location"], page
    for page in PUBLIC_PAGES:
        assert visitor.get(page).status_code == 200, page
    assert captain.get("/bid").status_code == 200
    assert "/login" in visitor.get("/bid").headers["Location"]
    assert boss.get("/teams/999").status_code == 404
    assert visitor.get("/register").status_code == 404


def test_home_sends_people_to_their_page(web):
    assert web("boss").get("/").headers["Location"] == "/setup"
    assert web("captain-a").get("/").headers["Location"] == "/bid"
    assert web().get("/").headers["Location"] == "/follow"


def test_captain_lands_on_bid_page_after_login(web):
    browser = web()
    browser.get("/bid")
    reply = browser.post("/login", data={"username": "captain-a", "password": "secret-pass"})
    assert browser.get(reply.headers["Location"]).headers["Location"] == "/bid"
    assert web().post("/login", data={"username": "captain-a", "password": "nope"}).status_code == 401


def test_changes_need_the_manager(web, league):
    p, t = league["players"][0], league["A"]
    for browser in (web(), web("captain-a")):
        for path in ("/setup", "/setup/reset", "/teams", f"/teams/{t}", f"/teams/{t}/delete", "/players", "/players/import",
                     f"/players/{p}", f"/players/{p}/delete", "/matches/generate", "/matches/1/score", "/matches/1/date"):
            assert browser.post(path, data={}).status_code == 302, path
    assert len(players.all_players("waiting")) == 3 and len(teams.all_teams()) == 2


def test_names_are_shown_as_text(web):
    players.add({"name": "<b>X</b>", "position": "Forward"})
    page = web("boss").get("/players").get_data(as_text=True)
    assert "&lt;b&gt;X&lt;/b&gt;" in page and "<b>X</b>" not in page


def test_script_in_live_data_cannot_escape(web, league):
    players.update(league["players"][0], {"name": "</script><script>alert(1)</script>", "position": "Forward"})
    auction.show_next(None, "Centre forward")
    assert "<script>alert(1)" not in web().get("/screen").get_data(as_text=True)


def test_settings_form(web):
    boss = web("boss")
    good = {"name": "Inter College Cup", "venue": "Main Ground", "event_date": "2027-01-24", "purse": "8000",
            "min_squad": "7", "max_squad": "12", "base_price": "100", "first_seconds": "30", "bid_seconds": "15"}
    assert boss.post("/setup", data=good).status_code == 302
    assert settings.get()["purse"] == 8000
    reply = boss.post("/setup", data={**good, "purse": "abc"})
    assert reply.status_code == 400 and "Budget must be a whole number" in reply.get_data(as_text=True)


def test_team_forms(web, league):
    boss = web("boss")
    form = {"name": "River Kings", "colour": "#0f766e", "captain_name": "Anil Varma", "captain_position": "Centre back",
            "username": "anil", "password": "secret-pass"}
    reply = boss.post("/teams", data={**form, "logo": (io.BytesIO(PNG), "l.png")})
    assert reply.status_code == 302
    team = teams.all_teams()[-1]
    assert team["captain"] == "Anil Varma"
    assert boss.get(f"/uploads/{team['logo']}").status_code == 200
    bad = boss.post("/teams", data={**form, "name": "Other"})
    assert bad.status_code == 400 and 'value="Other"' in bad.get_data(as_text=True)
    assert "secret-pass" not in bad.get_data(as_text=True)
    bad_logo = boss.post(f"/teams/{team['id']}", data={**form, "logo": (io.BytesIO(b"nope"), "l.png")})
    assert bad_logo.status_code == 400
    assert boss.post(f"/teams/{team['id']}", data={**form, "password": "", "name": "River City"}).status_code == 302
    assert boss.post(f"/teams/{team['id']}/delete").status_code == 302
    assert len(teams.all_teams()) == 2


def test_player_forms(web, league):
    boss = web("boss")
    assert boss.post("/players", data={"name": "New", "position": "Forward"}).status_code == 302
    assert boss.post("/players", data={"name": "New", "position": "Bowler"}).status_code == 400
    p = players.all_players("waiting")[-1]["id"]
    assert boss.post(f"/players/{p}", data={"name": "Newer", "position": "Forward", "goals": "4"}).status_code == 302
    assert players.get(p)["goals"] == 4
    assert boss.post(f"/players/{p}/delete").status_code == 302
    assert players.get(p) is None


def test_import_form(web):
    boss = web("boss")
    text = "name,position\nZoë Pinto,Forward\nBad,Bowler\n"
    reply = boss.post("/players/import", data={"file": (io.BytesIO(text.encode("cp1252")), "p.csv")})
    page = reply.get_data(as_text=True)
    assert "Row 3: position must be" in page
    assert "Zoë Pinto" in [p["name"] for p in players.all_players()]
    assert boss.post("/players/import", data={}).status_code == 400
    sample = boss.get("/players/sample.csv").get_data(as_text=True)
    before = len(players.all_players())
    assert players.import_csv(sample)[1] == [] and len(players.all_players()) > before


def test_match_forms(web, league):
    import matches

    boss = web("boss")
    assert boss.post("/matches/generate").status_code == 302
    m = matches.all_matches()[0]["id"]
    boss.post(f"/matches/{m}/score", data={"score1": "2", "score2": "1"})
    assert matches.all_matches()[0]["played"] == 1
    boss.post(f"/matches/{m}/score", data={"score1": "x", "score2": "1"})
    assert matches.all_matches()[0]["score1"] == 2
    page = web().get("/matches").get_data(as_text=True)
    assert "2 - 1" in page and "Save" not in page


def test_reset_needs_the_word(web, league):
    boss = web("boss")
    auction.show_next(None, "Centre forward")
    boss.post("/setup/reset", data={"word": "no"})
    assert auction.state()["player"]
    boss.post("/setup/reset", data={"word": "reset"})
    assert auction.state()["player"] is None


def test_uploads_folder_is_closed(web):
    assert web().get("/uploads/../test.db").status_code == 404
    assert web().get("/uploads/%2e%2e/test.db").status_code == 404
