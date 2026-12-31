# College Football Auction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A website for one inter-college football tournament: captains bid for players from their phones, and a big screen shows every bid live.

**Architecture:** The existing Flask + SQLite project is kept and reworked. The auction's whole state lives in the database, and the server alone decides which bid counts and when time is up. Each auction page keeps a request open that the server answers the moment something changes, so bids show at once and a phone that drops off catches up by itself.

**Tech Stack:** Python 3.10+, Flask 3, SQLite, Jinja2, plain CSS and JavaScript, waitress (to run it for many phones), pytest (tests only).

**Spec:** the "What we are building" section below, plus `mockups/index.html` for the look and wording.

---

## What we are building

### Who uses it

| Who | Signs in? | What they can do |
| --- | --- | --- |
| Auction manager (you) | Yes | Everything: settings, teams, players, running the auction, scores |
| Captain, one per team | Yes, login made by the manager | See the current player and bid for their own team only |
| Big screen and spectators | No | Watch the auction, squads, fixtures and points table |

### The day, start to finish

1. The manager sets the tournament name, budget, squad sizes, base price and timer.
2. The manager adds 5 to 7 teams (2 to 12 allowed), each with a logo, colour, captain and login.
3. The manager adds players one by one or from a spreadsheet saved as CSV. Photos are optional.
4. The manager opens the big screen on the projector. Captains log in on their phones.
5. The manager chooses a playing position, and a random waiting player from it is shown. Only that position comes up until it is finished or the manager switches. Everyone sees the player, but the timer is stopped and nobody can bid yet. The manager presses **Start**: bidding opens for every team and a 30-second timer begins.
6. A captain taps **Bid**: the big screen shows that team's logo and price, and the timer goes straight to 15 seconds. A higher bid sets it back to 15 and changes the logo.
7. The manager can press **Pause** at any time. The timer freezes on every screen and bidding stops. **Resume** carries on from the same second.
8. At zero, phones lock. The manager presses **Sold**, and the price leaves that team's budget. If nobody bid, the manager presses **Unsold**.
9. After the last player, unsold players can go into another round.
10. Squads can be printed. Fixtures are generated, scores entered, and the points table updates.

### Decisions to check

These are my choices. Say if any is wrong.

- **Captains count as one player in their squad and cost nothing.** They are never auctioned.
- **Teams start with 10,000 points.** Base price 200, squad 8 to 15, 30 seconds for the first bid and 15 after each bid. All can be changed in settings until the first player is shown.
- **Bids go up by** 100 below 1,000, by 200 from 1,000 to 2,999, and by 500 from 3,000.
- **Captains cannot bid before the timer starts or while it is paused.** Their Bid button is greyed out and says why.
- **The manager confirms each sale.** It does not happen by itself at zero.
- **A goalkeeper is not compulsory.** The squad page shows how many each team has.
- **A wrong sale can be undone** until the next player is shown.

### Left out

Public sign-up, hosting other people's tournaments, past auctions, payments, phone apps, WhatsApp or SMS messages. The home, past auctions, create tournament and player sign-up screens in the mockup are therefore not built.

### Approaches considered for live updates

- **The server holds each request until something changes (chosen).** Bids normally reach every screen in well under a tenth of a second on a good network. Works on any host and Wi-Fi, reconnects by itself, needs no extra library.
- **Pages ask twice a second.** Simpler, but up to half a second late. Kept only for spectators, every 2 seconds.
- **WebSockets.** No faster in practice here, and needs extra libraries, a special server and reconnect code. Not worth it for about ten devices.
- **Refreshing the page.** Simplest, but loses taps and flickers on the big screen.

---

## Global Constraints

- Python 3.10+, Flask>=3.0. The only new runtime dependency is waitress. pytest goes in `requirements-dev.txt`.
- No ORM, no CSS or JavaScript framework. Fonts are served from `static/`, so the site works with no internet.
- Football only. Positions are exactly the 10 in `db.POSITIONS`: GK, RB, CB, LB, CDM, CM, CAM, RW, LW, CF.
- All SQL uses `?` parameters. Passwords are stored hashed with `werkzeug.security`.
- Every bidding rule is checked on the server. Hidden buttons are never the only protection.
- Keep the `[Concept: ...]` comments, so all 20 course concepts in `PRESENTATION_GUIDE.md` still point at real code. The command-line app keeps working.
- Text contrast at least 4.5:1, tap targets at least 44px, no sideways scrolling at 360px, reduced motion respected.
- Tests use a temporary database, never `tournament/tournament.db`.
- Do not commit or push unless the user asks. No Claude attribution in any commit or pull request.
- `ANIMATED_DECK_SPEC.md` belongs to the user. Do not change it.

## Review Focus

1. A captain double-taps **Bid**: one bid is recorded, not two. (Task 3)
2. Two captains bid the same price at the same moment: exactly one is accepted; the other is told the new price. (Task 3)
3. The laptop or server restarts in the middle of a bid: the player, price, leader and deadline are still there. (Task 3)
4. The player spreadsheet comes from Excel, with a hidden byte-order mark, blank rows and mixed-case headings: good rows load, bad rows are listed by number. (Task 2)
5. A second manager tab or a double click on **Sold** must not sell the next player. (Task 3)

## File Structure

| File in `tournament/` | Change | Responsibility |
| --- | --- | --- |
| `db.py` | Rewrite schema | Tables, connections, `transaction()` |
| `settings.py` | New | Read and save tournament settings |
| `auth.py`, `decorators.py` | Modify | Hashed logins, manager and captain checks |
| `make_admin.py` | New | Create the manager's login from the terminal |
| `teams.py`, `players.py` | Modify | Teams, captains, squads, CSV import |
| `uploads.py` | New | Check and store logos and photos |
| `auction.py` | Rewrite | All bidding rules and auction state |
| `matches.py`, `standings.py`, `reports.py` | Modify | Fixtures, football table, exports |
| `app.py` | Modify | Pages and forms |
| `api.py` | New | Flask blueprint for live state, bids and manager actions |
| `static/style.css`, `static/live.js` | Rewrite / new | The mockup's look; live page updates |
| `templates/` | Rewrite | Pages listed in Tasks 5 to 7 |
| `main.py`, `seed.py`, `models.py` | Modify | Command-line app, sample football data |
| `serve.py` | New | Run the site for phones on the network |
| `../tests/` | New | One test file per module |

---

### Task 1: Database, settings and logins

**Files:** Modify `db.py`, `auth.py`, `decorators.py`, `requirements.txt`, `.gitignore`. Create `settings.py`, `make_admin.py`, `requirements-dev.txt`, `tests/conftest.py`, `tests/test_auth.py`.

**Interfaces, produces:**
- `db.transaction()`: context manager yielding a cursor after `BEGIN IMMEDIATE`; commits, or rolls back on any exception.
- `settings.get() -> dict` with `name, venue, event_date, purse, min_squad, max_squad, base_price, first_seconds, bid_seconds`; `settings.save(values: dict) -> list[str]` returns error messages, empty when saved.
- `auth.create_user(username, password, role, team_id=None) -> bool`; `auth.check_login(username, password) -> dict | None` with `username, role, team_id`; `auth.set_password(username, password) -> bool`.
- `web_admin_only`, `web_captain_only` in `decorators.py`.

**Tables:**
- `settings` (one row, id 1)
- `users(id, username UNIQUE, password_hash, role CHECK IN ('admin','captain'), team_id)`
- `teams(id, name UNIQUE, colour, logo, purse CHECK >= 0)`
- `players(id, name, position CHECK, college, jersey, photo, base_price CHECK > 0, matches, goals, assists, clean_sheets, saves, status CHECK IN ('waiting','sold','unsold','captain'), team_id, price, sold_at)`
- `bids(id, player_id, team_id, amount, placed_at)`; `passes(player_id, team_id, UNIQUE)`
- `auction(id 1, player_id, state CHECK IN ('idle','ready','running','paused','sold','unsold'), ends_at REAL, paused_ms INTEGER, round, version)`
- `matches` and `logs` as today. `team_players` is removed; squads come from `players.team_id`.

- [ ] Write tests: the stored value is not the password; right and wrong passwords; role `owner` is refused; a duplicate username returns `False`; `settings.save({'min_squad': 12, 'max_squad': 8})` returns an error; `transaction()` leaves nothing behind after an exception.
- [ ] Run `pytest tests/test_auth.py -v`. Expected: FAIL.
- [ ] Implement the interfaces. `DB_PATH` can be overridden by the `TOURNAMENT_DB` environment variable. The secret key comes from `SECRET_KEY`, or from a random `secret.key` file created on first run and ignored by git. Session cookies are `HttpOnly` and `SameSite=Lax`.
- [ ] `make_admin.py` asks for a username and hidden password. Remove the public `/register` route, its template and the CLI's free choice of role.
- [ ] Run the tests. Expected: PASS.

### Task 2: Teams, captains and players

**Files:** Modify `teams.py`, `players.py`. Create `uploads.py`, `tests/test_people.py`.

**Interfaces, produces:**
- `teams.create(name, colour, captain: dict, username, password, logo=None) -> tuple[int | None, str]`: makes the team, captain player and login in one transaction.
- `teams.all_teams() -> list[dict]` with `id, name, colour, logo, purse, size, captain`; `teams.squad(team_id) -> list[dict]`; `teams.update(...)`; `teams.delete(team_id) -> tuple[bool, str]`.
- `players.add(data: dict) -> tuple[int | None, str]`; `players.update(...)`; `players.delete(...)`; `players.all_players(status=None) -> list[dict]`.
- `players.import_csv(text: str) -> tuple[int, list[str]]`: number added, and messages such as `Row 4: position must be Goalkeeper, Defender, Midfielder or Forward`.
- `uploads.save_image(file, kind: str) -> str | None`: accepts PNG, JPEG and WebP up to 2 MB, checked by file content, stored under a random name.

- [ ] Write tests: a new team has size 1 and its full budget; a username already in use leaves no team behind; a captain is not in `all_players('waiting')`; the CSV cases in Review Focus 4; a text file renamed `.png` is refused; teams and sold players cannot be deleted once the auction has started.
- [ ] Run `pytest tests/test_people.py -v`. Expected: FAIL.
- [ ] Implement. CSV headings: `name, position, college, jersey, base_price, matches, goals, assists, clean_sheets, saves`. Only `name` and `position` are required; an empty base price uses the setting.
- [ ] Run the tests. Expected: PASS.

### Task 3: Auction rules

**Files:** Rewrite `auction.py`. Create `tests/test_auction.py`.

**Interfaces, consumes:** `db.transaction`, `settings.get`.
**Interfaces, produces** (every changing function returns `tuple[bool, str]`, uses one `transaction()` and adds 1 to `auction.version`):
- `step(amount: int) -> int`; `max_bid(purse, size, min_squad, max_squad, base_price) -> int`
- `show_next(expected_player_id=None)`, `place_bid(team_id, player_id, amount, now=None)`, `say_no(team_id, player_id)`
- `start_timer(player_id, now=None)`, `pause_timer(player_id, now=None)`, `resume_timer(player_id, now=None)`
- `undo_bid(player_id, now=None)`, `restart_timer(player_id, now=None)`, `sell(player_id, now=None)`, `mark_unsold(player_id, now=None)`, `undo_sale(player_id, now=None)`, `start_round()`
- `state(now=None) -> dict`: `version, state, round, player, base_price, price, leader_id, next_bid, remaining_ms, counts, teams, passes, coming_up, just_sold`

**Rules:**
- The first bid equals the base price; each later one equals `price + step(price)`. The amount sent must match exactly, or the reply is `Someone bid first. Check the new price.`
- `max_bid = purse - base_price * max(0, min_squad - size - 1)`, and 0 when the squad is full. `size` includes the captain.
- `show_next` sets the state to `ready`, with no deadline. Only `start_timer` moves it to `running`, with `ends_at = now + first_seconds` (30).
- Bids are accepted only while `running`. Otherwise the reply is `Wait for the auctioneer to start the timer.` or `The auction is paused.`
- `pause_timer` stores the time left in `paused_ms`; it is refused once time is up. `resume_timer` sets `ends_at = now + paused_ms / 1000`.
- An accepted bid sets `ends_at = now + bid_seconds` (15) and removes that team's "no". Bids at or after `ends_at` are refused.
- `sell` works only once time is up with a leading bid, and `mark_unsold` only once time is up with none.
- `undo_bid` and `restart_timer` set the timer to `bid_seconds` if a bid is leading, or `first_seconds` if none is. It keeps running, or stays paused if it was paused.
- `show_next` is refused while a player is `ready`, `running` or `paused`. Once the first player has been shown, `settings.save` accepts changes only to `first_seconds`, `bid_seconds`, `name`, `venue` and `event_date`.
- `undo_sale` returns the money and restarts the timer with the winning bid still leading. It works only before the next player is shown.

- [ ] Write tests with fixed `now` values:

```python
assert [auction.step(a) for a in (200, 999, 1000, 2999, 3000)] == [100, 100, 200, 200, 500]
assert auction.max_bid(10000, 1, 8, 15, 200) == 8800
assert auction.max_bid(5000, 15, 8, 15, 200) == 0

assert not auction.place_bid(A, p, 200, now=90)[0]    # timer not started
assert auction.start_timer(p, now=99)[0]
assert auction.state(now=99)["remaining_ms"] == 30000
assert auction.place_bid(A, p, 200, now=100)[0]
assert not auction.place_bid(A, p, 300, now=101)[0]   # already leading (double tap)
assert not auction.place_bid(B, p, 200, now=101)[0]   # old price
assert auction.place_bid(B, p, 300, now=110)[0]
assert auction.state(now=110)["remaining_ms"] == 15000
assert auction.pause_timer(p, now=114)[0]             # 11 seconds left
assert auction.state(now=500)["remaining_ms"] == 11000
assert not auction.place_bid(A, p, 400, now=500)[0]   # paused
assert not auction.sell(p, now=500)[0]                # paused is not time up
assert auction.resume_timer(p, now=600)[0]
assert not auction.sell(p, now=610.9)[0]
assert not auction.place_bid(A, p, 400, now=611)[0]   # time is up
assert not auction.pause_timer(p, now=611)[0]
assert auction.sell(p, now=611)[0]
assert not auction.sell(p, now=611)[0]                # double click
```

- [ ] Add tests: a timer that runs out with no bids allows Unsold but not Sold; 6 threads bid the same price at once and exactly 1 succeeds; the state, including a paused timer, is the same after closing and reopening the database; undoing a sale restores the budget; `show_next` with an old `expected_player_id`, or while a player is not finished, changes nothing; the budget setting cannot change after the first player is shown; a new round brings back only unsold players; budgets never go below 0.
- [ ] Run `pytest tests/test_auction.py -v`. Expected: FAIL.
- [ ] Implement, then run again. Expected: PASS.

### Task 4: Live connection

**Files:** Create `api.py`, `tests/test_api.py`. Modify `app.py`.

**Interfaces, produces:**
- `GET /api/state?v=<version>`: public. Returns `state()` as JSON, or an empty 204 when nothing has changed. With `&wait=1` it holds the request for up to 20 s and answers as soon as the version changes.
- `POST /api/bid` with `player_id, amount`, and `POST /api/no` with `player_id`: captains. The team always comes from the login.
- `POST /api/manager/<action>` with `player_id`, where action is `next, start, pause, resume, bid, undo, restart, sold, unsold, undo-sale, round`. `bid` also takes `team_id, amount`, for a captain whose phone has failed.
- Success is `{"ok": true, "message": ..., "state": ...}`. A broken rule returns 409 with the same shape and `ok: false`. Not logged in is 401; wrong role is 403.

- [ ] Write tests: a `team_id` sent by a captain is ignored; a captain calling `/api/manager/sold` gets 403; a visitor bidding gets 401; an unchanged version gets 204; public state contains no usernames or password data; text in place of a number gets 400.
- [ ] Run `pytest tests/test_api.py -v`. Expected: FAIL.
- [ ] Implement, then run again. Expected: PASS.

### Task 5: Setup pages

**Files:** Rewrite `static/style.css`, `templates/base.html`, `login.html`, `teams.html`, `players.html`. Create `templates/settings.html`, `templates/setup.html`, `tests/test_pages.py`. Remove templates no longer used, including `register.html`, `dashboard.html`, `_pipeline.html` and `_auth_intro.html`. Modify `app.py`.

- [ ] Write tests: each page returns 200 for the manager; captains and visitors are sent away from manager pages; a player named `<b>X</b>` is shown as text; the forms add, edit and delete.
- [ ] Move the mockup's styles into `style.css` and store the Archivo font in `static/`, with its licence file.
- [ ] Build the pages. After login, captains go to `/bid` and the manager to `/setup`, a checklist showing what is still missing: settings, at least 2 teams, players. The first player cannot be shown until it is complete.
- [ ] Teams page: add, edit, set a new captain password. Players page: add, edit, delete, CSV upload with a sample file to download.
- [ ] Run `pytest tests/test_pages.py -v`. Expected: PASS. Check the pages in the browser at 1280px and 360px.

### Task 6: Auction screens

**Files:** Create `static/live.js`, `templates/bid.html`, `templates/screen.html`, `templates/follow.html`. Rewrite `templates/auction.html`.

**Pages:** `/bid` (captain), `/auction` (manager), `/screen` (projector), `/follow` (spectators' phones), all matching the mockup.

- [ ] `live.js` keeps one waiting `/api/state` request open, or asks every 2 s on `/follow`. The captain who taps sees the result from the bid's own reply. It counts down locally from `remaining_ms` and inserts all names as text, never as HTML.
- [ ] A tapped button is disabled until the server replies. After 3 s without a reply, the page shows `Connection lost. Trying again.` and disables bidding until it reconnects.
- [ ] The manager's main button is **Start** when a player appears, then **Pause**, then **Resume** while paused. At zero it becomes **Sold** or **Unsold**. The big screen and phones show `Get ready` before the start and `Paused` during a pause.
- [ ] Manager keys: Space start, pause or resume, S sold, U unsold, Z undo, R restart timer, N next. They are ignored while typing in a field.
- [ ] The big screen shows the site address and a QR code while waiting for the first player. The QR image is drawn by a small script stored in `static/`, with its licence.
- [ ] Check in the browser with a manager, two captains and the big screen open: start timer, bid, outbid, no, pause, resume, time up, sold, undo sale, unsold, second round, page reload mid-bid, and server restart mid-bid.

### Task 7: Squads, matches and points table

**Files:** Modify `matches.py`, `standings.py`, `reports.py`, `app.py`. Rewrite `templates/matches.html`, `templates/standings.html`. Create `templates/squads.html`, `tests/test_matches.py`. Remove `templates/reports.html`; its downloads move to the squads and table pages.

**Interfaces, produces:** `matches.generate() -> tuple[bool, str]`; `matches.set_score(match_id, s1, s2) -> tuple[bool, str]`; `standings.table() -> list[dict]` with `team, played, won, drawn, lost, gf, ga, gd, points`.

- [ ] Write tests: 6 teams give 15 fixtures, no pair twice and no team twice on one day; generating again replaces unplayed fixtures, and is refused once a score exists; negative scores are refused; win 3, draw 1; ties are split by goal difference, then goals scored, then name; captains and visitors cannot enter scores.
- [ ] Run `pytest tests/test_matches.py -v`. Expected: FAIL.
- [ ] Implement, with editable match dates and scores that can be corrected. Squads print one clean list per team.
- [ ] Run again. Expected: PASS. Check the print preview.

### Task 8: Command-line app, sample data and documents

**Files:** Modify `main.py`, `seed.py`, `models.py`, `utils.py`, `readme.md`, `PRESENTATION_GUIDE.md`. Create `tests/test_cli.py`.

- [ ] `seed.py` adds 6 teams with captains and 40 football players. It refuses to run on a database that already has teams, and generates and prints the sample passwords.
- [ ] The command-line app uses the same functions as the website for players, teams, matches, table and reports. Its auction option shows the live state and runs the manager actions.
- [ ] Test: a scripted menu run logs in, lists teams and exits without an error.
- [ ] Update both documents: setup, auction-day steps, new tables, how bids are decided, and a file and line for each of the 20 course concepts. Check every reference.

### Task 9: Rehearsal

**Files:** Create `serve.py`, `tests/test_rehearsal.py`.

- [ ] `serve.py` runs waitress on `0.0.0.0:8000` with debug off, and prints the address phones should open.
- [ ] Rehearsal test: 7 captains and 30 spectators as separate clients play a full auction of 40 players against a running server. Expected: every price matches the bids, no budget is below 0, no squad is over the limit, and 95 in 100 accepted bids reach every waiting screen within 200 ms.
- [ ] Run `pytest -v`. Expected: all PASS.
- [ ] Open every page at 1280px and 360px, and check there are no console errors.
- [ ] With the user: open the site on two real phones over their Wi-Fi and run one player through.

---

## What I need from you

- Before the event: team names, captains, logos, and the player list as a spreadsheet.
- Before Task 9 finishes: same Wi-Fi or online. The site works either way. Online needs a hosting account that you create, on a service that keeps files between restarts, because the database is a file.
