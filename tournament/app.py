"""The website: pages and forms. The live auction itself is in api.py."""

import os
import secrets
import socket
import sys
from typing import Any, Optional

# Ensure local tournament directory is on path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# [Concept: Modules] flask module for web framework
from flask.sessions import SecureCookieSessionInterface
from flask import (
    Flask, Response, abort, flash, redirect, render_template, request, send_file, send_from_directory, session, url_for,
)

import auction
import auth
import db
import matches
import players
import reports
import settings
import standings
import teams
import uploads
from api import api
from decorators import web_admin_only, web_captain_only, web_user

# A whole squad list with its photos. Cloudflare's public link stops at 100 MB.
IMPORT_BYTES: int = 95 * 1024 * 1024


def secret_key() -> str:
    """Return the key that signs login cookies, creating one on the first run."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    os.makedirs(db.DATA_DIR, exist_ok=True)
    path = os.path.join(db.DATA_DIR, "secret.key")
    if not os.path.exists(path):
        # [Concept: File handling] Write with open(...), readable only by this user
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            file.write(secrets.token_hex(32))
    with open(path, encoding="utf-8") as file:
        return file.read().strip()


class LoginCookie(SecureCookieSessionInterface):
    """Send the login cookie only over HTTPS on the public link, and still work on local Wi-Fi."""

    def get_cookie_secure(self, app: Flask) -> bool:
        return request.is_secure


app = Flask(__name__)
app.session_interface = LoginCookie()
# [Concept: Basic I/O, variables, constants, scope] Site configuration
app.secret_key = secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",  # other websites can't send forms or bids in a captain's name
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    PUBLIC_URL="",  # filled in by serve.py --public
)
app.register_blueprint(api)
db.init_db()


@app.before_request
def use_https() -> Any:
    """Move visitors of the public link from http to https. Cloudflare marks its requests with Cf-Ray."""
    if "Cf-Ray" in request.headers and not request.is_secure:
        return redirect(request.url.replace("http://", "https://", 1), code=308)
    return None


@app.after_request
def protect(response: Response) -> Response:
    """Allow only this site's own scripts, styles and pictures."""
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.context_processor
def shared() -> dict[str, Any]:
    """Give every template the tournament settings and the person logged in."""
    return {"tournament": settings.get(), "user": web_user(), "positions": db.POSITIONS}


@app.template_filter("initials")
def initials(name: str) -> str:
    """Turn 'Harbour Hawks' into 'HH' for teams without a logo."""
    return "".join(word[0] for word in name.split())[:2].upper()


@app.errorhandler(404)
def not_found(_: Exception) -> tuple[str, int]:
    """Show a friendly page for a wrong address."""
    return render_template("error.html", title="Page not found", text="Check the address, or go back to the start."), 404


@app.errorhandler(413)
def too_big(_: Exception) -> tuple[str, int]:
    """Explain an upload that is too large."""
    return render_template("error.html", title="That file is too big", text="Choose pictures smaller than 5 MB. If you are adding many players, add the photos in two or three groups."), 413


def report(ok: bool, message: str) -> None:
    """Show a message at the top of the next page."""
    flash(message, "success" if ok else "error")


def picture(field: str, kind: str) -> tuple[Optional[str], str]:
    """Store an uploaded picture. Returns its file name and an error message."""
    file = request.files.get(field)
    if file is None or not file.filename:
        return None, ""
    name = uploads.save_image(file, kind)
    return name, "" if name else "Pictures must be PNG, JPEG or WebP, and smaller than 5 MB."


# --- Getting in ---


@app.get("/")
def index() -> Any:
    """Send everyone to the page they need."""
    user = web_user()
    if user is None:
        return redirect(url_for("follow"))
    return redirect(url_for("setup" if user["role"] == "admin" else "bid"))


@app.route("/login", methods=["GET", "POST"])
def login() -> Any:
    """Log in the auctioneer or a captain."""
    if request.method == "POST":
        username = request.form.get("username", "")
        if not auth.may_try(request.remote_addr, username):
            flash("Too many tries. Wait a minute, then try again.", "error")
            return render_template("login.html", username=username, has_admin=True), 429
        user = auth.check_login(username, request.form.get("password", ""))
        if user is not None:
            auth.login_worked(request.remote_addr, username)
            session.clear()
            session["username"] = user["username"]
            session["mark"] = auth.session_mark(user["username"])
            session.permanent = True  # a phone that restarts stays logged in
            return redirect(url_for("index"))
        flash("Wrong username or password.", "error")
        return render_template("login.html", username=username, has_admin=True), 401
    return render_template("login.html", username="", has_admin=auth.has_admin())


@app.post("/logout")
def logout() -> Any:
    """Log out."""
    session.clear()
    return redirect(url_for("login"))


# --- Setting up ---


@app.route("/setup", methods=["GET", "POST"])
@web_admin_only
def setup() -> Any:
    """Show what is still missing, and the tournament settings."""
    values, status = settings.get(), 200
    if request.method == "POST":
        errors = settings.save(request.form.to_dict())
        if not errors:
            flash("Settings saved.", "success")
            return redirect(url_for("setup"))
        for error in errors:
            flash(error, "error")
        values, status = {**values, **request.form.to_dict()}, 400
    view = auction.state()
    return render_template("setup.html", values=values, team_count=len(view["teams"]), counts=view["counts"], live=view), status


@app.post("/setup/reset")
@web_admin_only
def setup_reset() -> Any:
    """Put the auction back to the beginning after a practice run."""
    if request.form.get("word", "").strip().lower() == "reset":
        report(*auction.reset())
    else:
        flash("Type the word reset to confirm. Nothing was changed.", "error")
    return redirect(url_for("setup"))


def captain_form() -> dict[str, Any]:
    """Collect the captain's fields from a team form."""
    # [Concept: Strings] startswith() and slicing
    return {k[len("captain_"):]: v for k, v in request.form.items() if k.startswith("captain_")}


def save_team(team_id: Optional[int]) -> bool:
    """Create or change a team from the submitted form."""
    logo, logo_error = picture("logo", "logo")
    photo, photo_error = picture("photo", "photo")
    if logo_error or photo_error:
        ok, message = False, logo_error or photo_error
    else:
        # [Concept: Functions] The same details go to create() and update()
        details = (request.form.get("name", ""), request.form.get("colour", ""), captain_form(),
                   request.form.get("username", ""), request.form.get("password", ""), logo, photo)
        result = teams.create(*details) if team_id is None else teams.update(team_id, *details)
        ok, message = bool(result[0]), result[1]
    if not ok:
        uploads.remove(logo)
        uploads.remove(photo)
    report(ok, message)
    return ok


@app.route("/teams", methods=["GET", "POST"])
@web_admin_only
def team_list() -> Any:
    """List teams and add new ones."""
    if request.method == "POST" and save_team(None):
        return redirect(url_for("team_list"))
    rows = teams.all_teams()
    form = request.form.to_dict()
    used = {t["colour"] for t in rows}
    page = render_template("teams.html", teams=rows, form=form, captain=captain_form(), used=used,
                           colours=teams.COLOURS, max_teams=teams.MAX_TEAMS)
    return page, 400 if request.method == "POST" else 200


@app.route("/teams/<int:team_id>", methods=["GET", "POST"])
@web_admin_only
def team_edit(team_id: int) -> Any:
    """Change one team, its captain or the captain's login."""
    rows = teams.all_teams()
    team = next((t for t in rows if t["id"] == team_id), None)
    if team is None:
        abort(404)
    form, captain, status = team, players.get(team["captain_id"]), 200
    if request.method == "POST":
        if save_team(team_id):
            return redirect(url_for("team_list"))
        form, captain, status = {**team, **request.form.to_dict()}, {**captain, **captain_form()}, 400
    used = {t["colour"] for t in rows if t["id"] != team_id}
    return render_template("team_edit.html", team=team, form=form, captain=captain, used=used, colours=teams.COLOURS), status


@app.post("/teams/<int:team_id>/delete")
@web_admin_only
def team_delete(team_id: int) -> Any:
    """Remove a team before the auction starts."""
    report(*teams.delete(team_id))
    return redirect(url_for("team_list"))


@app.route("/players", methods=["GET", "POST"])
@web_admin_only
def player_list() -> Any:
    """List players and add new ones."""
    if request.method == "POST":
        photo, error = picture("photo", "photo")
        player_id, message = (None, error) if error else players.add(request.form.to_dict(), photo)
        report(player_id is not None, message)
        if player_id is not None:
            return redirect(url_for("player_list"))
        uploads.remove(photo)
    return players_page(request.form.to_dict(), []), 400 if request.method == "POST" else 200


def sheet_text() -> Optional[str]:
    """Return the text of the chosen CSV file, or None if none was chosen."""
    file = request.files.get("file")
    if file is None or not file.filename:
        return None
    raw = file.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")  # what older versions of Excel save


def chosen_pictures() -> tuple[dict[str, bytes], list[str]]:
    """Return the chosen player photos by file name, and what was wrong with the others."""
    pictures: dict[str, bytes] = {}
    problems = []
    for file in request.files.getlist("photos"):
        if not file.filename:
            continue
        content = file.stream.read(uploads.MAX_BYTES + 1)
        if len(content) > uploads.MAX_BYTES or uploads.extension_of(content) is None:
            problems.append(f"{file.filename} wasn't used. Pictures must be JPG, PNG or WebP, and smaller than 5 MB")
        elif file.filename in pictures:
            problems.append(f"{file.filename} was chosen twice. Only the first was used")
        else:
            pictures[file.filename] = content
    return pictures, problems


def players_page(form: dict[str, Any], problems: list[str]) -> str:
    """Draw the list of players with the forms for adding more."""
    everyone = [p for p in players.all_players() if p["status"] != "captain"]
    return render_template("players.html", players=everyone, form=form, problems=problems)


@app.post("/players/import")
@web_admin_only
def player_import() -> Any:
    """Add players from a CSV file, with their photos."""
    request.max_content_length = IMPORT_BYTES
    text, (pictures, problems) = sheet_text(), chosen_pictures()
    photos = {name: uploads.save_bytes(content, "photo") for name, content in pictures.items()}
    added = used = 0
    if text is not None:
        added, used, wrong = players.import_csv(text, photos)
        problems = wrong + problems
    elif not photos and not problems:
        flash("Choose a CSV file first.", "error")
    used += players.add_photos(photos)  # pictures of players who were in the list already
    for name, stored in photos.items():
        uploads.remove(stored)
        problems.append(f"{name} wasn't used, because it matches no player")
    if text is not None or used:
        report(added > 0 or used > 0, f"{added} player{'' if added == 1 else 's'} added"
               + (f", {used} photo{'' if used == 1 else 's'} matched." if used else "."))
    return players_page({}, problems), 200 if added or used else 400


@app.post("/players/pack")
@web_admin_only
def player_pack() -> Any:
    """Turn a CSV file and its photos into one CSV file that holds the photos."""
    request.max_content_length = IMPORT_BYTES
    text, (pictures, problems) = sheet_text(), chosen_pictures()
    if text is None or not (pictures or problems):
        flash("Choose the CSV file and the photos first.", "error")
        return players_page({}, []), 400
    packed, wrong = players.pack_csv(text, pictures)
    if wrong or problems:
        flash("The file wasn't made. Put these right and try again.", "error")
        return players_page({}, wrong + problems), 400
    return Response("\ufeff" + packed, mimetype="text/csv",  # the mark tells Excel it is UTF-8
                    headers={"Content-Disposition": "attachment; filename=players-with-photos.csv"})


@app.get("/players/sample.csv")
@web_admin_only
def player_sample() -> Any:
    """Download an example spreadsheet with the right headings."""
    text = "name,position,photo\nExample Striker,CF,striker.jpg\nExample Keeper,GK,keeper.jpg\n"
    return Response(text, mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=players-example.csv"})


@app.route("/players/<int:player_id>", methods=["GET", "POST"])
@web_admin_only
def player_edit(player_id: int) -> Any:
    """Change one player."""
    player = players.get(player_id)
    if player is None:
        abort(404)
    form, status = player, 200
    if request.method == "POST":
        photo, error = picture("photo", "photo")
        ok, message = (False, error) if error else players.update(player_id, request.form.to_dict(), photo)
        report(ok, message)
        if ok:
            return redirect(url_for("player_list"))
        uploads.remove(photo)
        form, status = {**player, **request.form.to_dict()}, 400
    return render_template("player_edit.html", player=player, form=form), status


@app.post("/players/<int:player_id>/delete")
@web_admin_only
def player_delete(player_id: int) -> Any:
    """Remove a player who hasn't been sold."""
    report(*players.delete(player_id))
    return redirect(url_for("player_list"))


# --- The live auction pages, all drawn by static/live.js ---


def live_page(kind: str, title: str, **extra: Any) -> str:
    """Render a live page with the current state inside, so it shows at once."""
    template = "screen.html" if kind == "screen" else "live.html"
    return render_template(template, kind=kind, title=title, state=auction.state(), **extra)


@app.get("/auction")
@web_admin_only
def control() -> str:
    """The auctioneer's buttons."""
    return live_page("auction", "Auction")


@app.get("/bid")
@web_captain_only
def bid() -> str:
    """A captain's bidding page."""
    return live_page("bid", "Bid", team_id=web_user()["team_id"])


@app.get("/screen")
def screen() -> str:
    """The big screen for the projector."""
    return live_page("screen", "Big screen", address=site_address())


@app.get("/follow")
def follow() -> str:
    """The auction on a spectator's phone."""
    return live_page("follow", "Live auction")


def site_address() -> str:
    """Return the address phones should open.

    With a public link, that link. Otherwise, when the big screen is opened as
    localhost, phones need this computer's network address instead.
    """
    if app.config["PUBLIC_URL"]:
        return app.config["PUBLIC_URL"] + "/"
    host = request.host.split(":")[0]
    if host not in ("localhost", "127.0.0.1"):
        return request.host_url
    address = lan_ip()
    if address == "127.0.0.1":
        return ""  # no network found: better no QR code than one that opens nothing
    port = request.host.partition(":")[2]
    return f"http://{address}{':' + port if port else ''}/"


def lan_ip() -> str:
    """Find this computer's address on the local network. Sends nothing."""
    # The first finds any normal network. The others are for a laptop that is itself
    # the hotspot, on Linux, Windows and macOS.
    for target in ("10.255.255.255", "10.42.0.2", "192.168.137.2", "192.168.2.2"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((target, 1))
                return str(probe.getsockname()[0])
            except OSError:
                continue
    return "127.0.0.1"


# --- After the auction ---


@app.get("/squads")
def squads() -> str:
    """Every team's players and prices, ready to print."""
    rows = [{**t, "players": teams.squad(t["id"])} for t in teams.all_teams()]
    return render_template("squads.html", teams=rows)


@app.get("/matches")
def match_list() -> str:
    """Points table, fixtures and results."""
    rows = matches.all_matches()
    return render_template(
        "matches.html",
        table=standings.table(),
        fixtures=[m for m in rows if not m["played"]],
        results=[m for m in reversed(rows) if m["played"]],
    )


@app.post("/matches/generate")
@web_admin_only
def match_generate() -> Any:
    """Make the fixture list."""
    report(*matches.generate())
    return redirect(url_for("match_list"))


@app.post("/matches/<int:match_id>/score")
@web_admin_only
def match_score(match_id: int) -> Any:
    """Enter, correct or remove a score."""
    if request.form.get("remove"):
        report(*matches.clear_score(match_id))
        return redirect(url_for("match_list"))
    # [Concept: Control] try/except around text from a form
    try:
        score1, score2 = int(request.form.get("score1", "")), int(request.form.get("score2", ""))
    except ValueError:
        flash("Enter both scores as whole numbers.", "error")
    else:
        report(*matches.set_score(match_id, score1, score2))
    return redirect(url_for("match_list"))


@app.post("/matches/<int:match_id>/date")
@web_admin_only
def match_date(match_id: int) -> Any:
    """Move a match to another day."""
    report(*matches.set_date(match_id, request.form.get("date", "")))
    return redirect(url_for("match_list"))


@app.get("/download/<kind>")
@web_admin_only
def download(kind: str) -> Any:
    """Download squads, the points table or everything."""
    exports = {"squads": reports.export_squads, "table": reports.export_table, "everything": reports.export_json}
    if kind not in exports:
        abort(404)
    return send_file(exports[kind](), as_attachment=True)


@app.get("/uploads/<name>")
def uploaded(name: str) -> Any:
    """Serve a logo or photo."""
    return send_from_directory(uploads.folder(), name, max_age=86400)


if __name__ == "__main__":
    print("For phones and the big screen, run serve.py instead.")
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", threaded=True)
