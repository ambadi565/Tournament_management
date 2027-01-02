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
    auction.show_next(None, "Attacker")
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
    assert players.import_csv(sample)[0] == 2 and len(players.all_players()) > before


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
    auction.show_next(None, "Attacker")
    boss.post("/setup/reset", data={"word": "no"})
    assert auction.state()["player"]
    boss.post("/setup/reset", data={"word": "reset"})
    assert auction.state()["player"] is None


def test_uploads_folder_is_closed(web):
    assert web().get("/uploads/../test.db").status_code == 404
    assert web().get("/uploads/%2e%2e/test.db").status_code == 404


def test_forms_ask_only_for_name_position_and_photo(web, league):
    boss = web("boss")
    p = players.add({"name": "Full", "position": "CF", "college": "Hill", "jersey": "9", "goals": "4", "base_price": "300"})[0]
    for page in ("/teams", f"/teams/{league['A']}", "/players", f"/players/{p}"):
        html = boss.get(page).get_data(as_text=True)
        assert 'name="photo"' in html
        for field in ("college", "jersey", "base_price", "matches", "goals", "saves"):
            assert f'name="{field}"' not in html and f'name="captain_{field}"' not in html
    # Saving the short form keeps details that came from a spreadsheet.
    assert boss.post(f"/players/{p}", data={"name": "Renamed", "position": "CF"}).status_code == 302
    row = players.get(p)
    assert (row["name"], row["college"], row["jersey"], row["goals"], row["base_price"]) == ("Renamed", "Hill", 9, 4, 300)


def test_screens_leave_out_empty_stats(league):
    import auction
    base = {**players.get(players.add({"name": "Plain", "position": "CF"})[0])}
    assert auction._player_view(base)["stats"] == []
    assert auction._player_view({**base, "goals": 2})["stats"] == [["Matches", 0], ["Goals", 2], ["Assists", 0]]


PNG = b"\x89PNG\r\n\x1a\n"


def _stored(fresh_db):
    folder = fresh_db / "uploads"
    return {f.name for f in folder.iterdir()} if folder.exists() else set()


def test_import_52_players_with_photos(web, league, fresh_db):
    boss = web("boss")
    codes = ["GK", "CB", "CM", "CF"]
    text = "name,position,photo\n" + "".join(f"Star {i},{codes[i % 4]},IMG_{i}.JPG\n" for i in range(52))
    pictures = [(io.BytesIO(PNG + str(i).encode() + b"x" * 300_000), f"img_{i}.jpg") for i in range(52)]
    reply = boss.post("/players/import", data={"file": (io.BytesIO(text.encode()), "p.csv"), "photos": pictures})
    assert reply.status_code == 200
    assert "52 players added, 52 photos matched." in reply.get_data(as_text=True)
    stars = [p for p in players.all_players() if p["name"].startswith("Star")]
    for p in stars:  # each has their own picture, not someone else's
        content = (fresh_db / "uploads" / p["photo"]).read_bytes()
        assert content[8:].rstrip(b"x") == p["name"].split()[1].encode()
    assert len(_stored(fresh_db)) == 52


def test_photos_by_name_and_later(web, league, fresh_db):
    boss = web("boss")

    def send(csv_text=None, *names):
        data = {"photos": [(io.BytesIO(PNG + n.encode()), n) for n in names]}
        if csv_text:
            data["file"] = (io.BytesIO(csv_text.encode()), "p.csv")
        reply = boss.post("/players/import", data=data)
        return reply.status_code, reply.get_data(as_text=True)

    sheet = "name,position,photo\nAsha Rao,CF,\nBinu K,GK,gone.png\nരമ്യ,CB,\nDev,CM,https://drive.google.com/x\n"
    status, page = send(sheet, "asha_rao.png", "രമ്യ.png", "stranger.png")
    assert status == 200 and "4 players added, 2 photos matched." in page
    assert "gone.png wasn" in page and "Links don" in page and "stranger.png wasn" in page
    photo = {p["name"]: p["photo"] for p in players.all_players()}
    assert photo["Asha Rao"] and photo["രമ്യ"] and not photo["Binu K"] and not photo["Dev"]
    assert len(_stored(fresh_db)) == 2

    assert send(None, "Binu K.png")[0] == 200  # photos alone
    status, page = send(sheet, "gone.png", "asha rao.png")  # the same sheet again only adds pictures
    assert status == 200 and "0 players added, 2 photos matched." in page
    assert len([p for p in players.all_players() if p["name"] == "Asha Rao"]) == 1
    assert len(_stored(fresh_db)) == 3  # replaced pictures are deleted
    assert send(None, "nobody.png")[0] == 400
    bad = boss.post("/players/import", data={"photos": [(io.BytesIO(b"heic"), "Dev.heic")]})
    assert bad.status_code == 400 and "Dev.heic wasn" in bad.get_data(as_text=True)


def test_photos_inside_the_sheet(web, league, fresh_db):
    import base64
    boss = web("boss")

    def files(text, *names):
        return {"file": (io.BytesIO(text.encode()), "p.csv"),
                "photos": [(io.BytesIO(PNG + n.encode() * 30_000), n) for n in names]}

    # Make one file from a sheet and its pictures, then add the players from that file alone.
    sheet = "name,position,photo\nAsha,CF,a.png\nരമ്യ,GK,\nPlain,CB,\n"
    packed = boss.post("/players/pack", data=files(sheet, "a.png", "രമ്യ.png"))
    assert packed.status_code == 200 and "attachment" in packed.headers["Content-Disposition"]
    assert "Asha" not in [p["name"] for p in players.all_players()]
    reply = boss.post("/players/import", data={"file": (io.BytesIO(packed.data), "packed.csv")})
    assert "3 players added, 2 photos matched." in reply.get_data(as_text=True)
    photo = {p["name"]: p["photo"] for p in players.all_players()}
    assert (fresh_db / "uploads" / photo["Asha"]).read_bytes() == PNG + b"a.png" * 30_000
    assert photo["രമ്യ"] and not photo["Plain"]
    assert boss.post("/players/pack", data=files(sheet, "stranger.png")).status_code == 400

    # Made elsewhere: no "data:" start, an unquoted "data:" start, and one that Excel cut short.
    raw = base64.b64encode(PNG + b"y" * 60_000).decode()
    text = f"name,position,photo\nBare,CF,{raw}\nFull,CF,data:image/png;base64,{raw}\nCut,CF,{raw[:32767]}\n"
    added, used, problems = players.import_csv(text)
    assert (added, used, len(problems)) == (3, 2, 1)
    assert "Cut was added without a photo" in problems[0] and len(problems[0]) < 250
    added, used, _ = players.import_csv(text.replace(",", ";", 2).replace("CF,", "CF;").replace("Bare,", "Bar;").replace("Full,", "Ful;").replace("Cut,", "Cu;"))
    assert (added, used) == (3, 2)
