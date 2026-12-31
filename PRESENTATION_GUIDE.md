# College Football Auction: project and presentation guide

For the project evaluation, the architecture review and the live class presentation.

1. [What it does](#1-what-it-does)
2. [How it is built](#2-how-it-is-built)
3. [File by file](#3-file-by-file)
4. [The interesting parts](#4-the-interesting-parts)
5. [Database](#5-database)
6. [All 20 course concepts](#6-all-20-course-concepts)
7. [Presentation script](#7-presentation-script)
8. [Questions you may be asked](#8-questions-you-may-be-asked)

---

## 1. What it does

It runs one inter-college football tournament, from adding teams to the final points table. Its centre is a live player auction: captains bid from their phones, and the projector shows the player, the price and the leading team's logo the moment a bid arrives.

- **Two interfaces.** A website, and a terminal menu that uses the same functions.
- **Few dependencies.** Python's standard library, SQLite, Flask, and waitress to serve many phones at once. No ORM, login package, or CSS or JavaScript framework.
- **The server decides.** Phones only ask. Price, time, budget and squad size are all checked in one database transaction.
- **Tested.** `tests/` covers the rules, the pages and simultaneous bids. `tests/rehearsal.py` measures bid speed.

## 2. How it is built

```mermaid
graph TD
    subgraph Screens
        CLI[Terminal: main.py]
        Pages[Pages: app.py + templates]
        Live[Live screens: static/live.js]
    end
    subgraph Rules
        API[api.py]
        Auction[auction.py]
        People[teams.py, players.py, settings.py]
        League[matches.py, standings.py, reports.py]
    end
    DB[(db.py: tournament.db)]
    CLI --> Auction & People & League
    Pages --> People & League
    Live --> API --> Auction
    Auction --> DB
    People --> DB
    League --> DB
```

## 3. File by file

| File | What it does |
| --- | --- |
| `db.py` | Tables, connections, transactions, and waking the screens that wait for a change |
| `settings.py` | Tournament name, budget, squad sizes and timer. Money and squad rules lock once the auction starts |
| `auth.py` | Logins with hashed passwords, for the manager and the captains |
| `make_admin.py` | Creates or resets the manager's login |
| `decorators.py` | `@login_required`, `@admin_only`, `@log_action`, `@timer`, and the website's versions |
| `players.py` | Adding, changing and importing players from CSV |
| `teams.py` | Teams with their captain and the captain's login |
| `uploads.py` | Checks and stores logos and photos |
| `auction.py` | The auction rules: timer, bids, sales, undo and rounds |
| `api.py` | The addresses that live screens call to bid and to receive updates |
| `matches.py` | Round-robin fixtures, dates and scores |
| `standings.py` | The points table |
| `reports.py` | CSV and JSON exports, and the recursive squad report |
| `models.py` | Classes Player, Team, Match and Tournament, showing the OOP relationships |
| `utils.py` | Small helpers showing data types, operators and the four kinds of function |
| `app.py` | The website's pages and forms |
| `serve.py` | Starts the site for the local network, or with `--public` through a Cloudflare link |
| `main.py` | The terminal menu |
| `seed.py` | Sample teams and players for a demo |
| `templates/` | Jinja2 pages. `_macros.html` holds shared drawings and form fields |
| `static/live.js` | Draws the auctioneer, captain, spectator and big screens |
| `static/forms.js` | Shrinks photos before upload and asks before deleting |
| `static/style.css` | All styling |
| `static/qrcode.js`, `archivo*` | QR code script (MIT) and font (Open Font License), stored here so no internet is needed |

`models.py` and `utils.py` demonstrate concepts. The website and terminal work directly with database rows, and use only the formatting helpers from `utils.py`.

## 4. The interesting parts

### A. One bid, safely (`auction.py`, `place_bid()`)

Two captains can press Bid in the same instant. `BEGIN IMMEDIATE` makes SQLite handle one bid at a time. Inside that transaction the function checks:

1. This player is still open and the timer is running.
2. The time hasn't run out, read *after* getting the lock, so a late bid stays late.
3. This team isn't already leading.
4. The amount is exactly the next price. The slower of two equal bids fails here.
5. The squad has room and the budget allows it.

The table also has `UNIQUE(player_id, amount)`, so two equal bids can't be stored even if the code were wrong.

### B. Money kept back (`max_bid()`)

A team must be able to finish its smallest allowed squad. With 10,000 left, 1 player, a smallest squad of 8 and a base price of 200, the team still needs 6 players after this one, so it can bid at most 10,000 − 6 × 200 = 8,800.

### C. Instant updates without refreshing

Each screen asks `/api/state?v=12&wait=1`, meaning "answer when something is newer than version 12". The server holds that request on a `threading.Condition`. When a bid is saved, it wakes every waiting request. This is called **long polling**.

The server stores when the timer *ends*. Screens receive the time left and count down on their own, so nothing is sent every second, and a restart doesn't lose the timer.

### D. The timer

It starts only when the auctioneer presses Start: 30 seconds for the first bid. Every bid sets it to 15. The auctioneer can pause and resume it. All these times can be changed on Setup.

### E. Random draw by position (`show_next()`)

The auctioneer chooses one of 10 positions. The server picks the next player with `random.choice()` from those still waiting in that position, at the moment the button is pressed. Nobody can know the order beforehand, and nobody comes up twice in a round.

### F. Fixtures (`matches.py`, `generate()`)

This is the **circle method**. One team stays still while the others move round it, one place per day. Every pair meets once and no team plays twice in a day. With an odd number of teams, one rests each day.

### G. Points table (`standings.py`, `table()`)

`UNION ALL` turns each match into two rows, one per team. Then `LEFT JOIN`, `CASE WHEN`, `GROUP BY` and `HAVING` count wins, draws, losses and goals. Python sorts the result with a lambda:

```python
sorted(rows, key=lambda r: (-r["points"], -r["gd"], -r["gf"], r["team"].lower()))
```

### H. Object-oriented relationships (`models.py`)

- **Association:** an auction works with teams, and neither owns the other.
- **Aggregation:** a `Team` has `Player` objects, and a player exists without a team.
- **Composition:** a `Tournament` creates and owns its `Match` objects.

### I. Stacked decorators

```python
@login_required   # someone is logged in
@admin_only       # and they are the manager
@log_action       # write it to actions.log
@timer            # print how long it took
def add_player() -> None:
```

## 5. Database

SQLite with `PRAGMA foreign_keys = ON`, and write-ahead logging so screens can read while a bid is saved.

```mermaid
erDiagram
    teams ||--o{ players : "has"
    teams ||--|| users : "captain's login"
    teams ||--o{ bids : "places"
    players ||--o{ bids : "receives"
    players ||--o{ passes : "is refused in"
    teams ||--o{ passes : "says no"
    teams ||--o{ matches : "plays"
    auction |o--o| players : "is showing"
    settings {
        int purse
        int min_squad
        int max_squad
        int first_seconds
        int bid_seconds
    }
    players {
        string name
        string position "one of 10, from Goalkeeper to Centre forward"
        string status "waiting, sold, unsold, captain"
        int team_id FK
        int price
    }
    bids {
        int player_id FK
        int team_id FK
        int amount "unique for each player"
    }
    auction {
        string state "idle, ready, running, paused, sold, unsold"
        real ends_at
        int version "goes up with every change"
    }
```

## 6. All 20 course concepts

Search the code for `[Concept:` to find each one.

| # | Concept | Where | Example |
| --- | --- | --- | --- |
| 1 | Basic I/O, variables, constants, scope | `auth.py`, `app.py` | `global current_user`, `input()`, `print()` |
| 2 | Data types | `utils.py`, `players.py` | dict of short position names |
| 3 | Operators | `auction.py`, `utils.py` | `is not None`, `and`, `//`, `%`, `in` |
| 4 | Modules | `db.py`, `matches.py`, `reports.py` | `sqlite3`, `random`, `datetime`, `json`, `csv` |
| 5 | Control | `auction.py`, `auth.py`, `app.py` | `step()` with `if/elif/else` |
| 6 | match-case | `main.py`, `api.py` | one case per menu choice or button |
| 7 | Loops | `matches.py`, `auction.py`, `main.py` | nested loops for days and pairs |
| 8 | Transfer | `auction.py`, `main.py` | `break`, `continue`, `pass` |
| 9 | datetime | `matches.py` | `date.today() + timedelta(days=1)` |
| 10 | Sequences | `utils.py`, `teams.py`, `seed.py` | list, tuple, set, dict |
| 11 | Strings | `utils.py`, `players.py`, `main.py` | `split()`, `join()`, `title()`, f-strings |
| 12 | File handling | `reports.py`, `uploads.py` | `csv.writer`, `json.dump`, binary write |
| 13 | Functions, four types | `utils.py` | with and without arguments and return values |
| 14 | Recursion | `reports.py` | `recursive_report()` walks teams, then players |
| 15 | Lambda | `standings.py`, `utils.py` | sorting the points table |
| 16 | `*args` and `**kwargs` | `auction.py`, `decorators.py` | `log_bid(*bids, **details)` |
| 17 | Decorators | `decorators.py`, `players.py`, `teams.py` | four stacked on `add_player()` |
| 18 | OOP | `models.py` | Player, Team, Match, Tournament |
| 19 | Relationships | `models.py` | association, aggregation, composition |
| 20 | SQLite | `db.py`, `standings.py`, `auction.py` | constraints, joins, transactions, `?` parameters |

## 7. Presentation script

**Before class.** Use a demo database so the real one stays clean, and note the logins `seed.py` prints:

```bash
cd tournament
export TOURNAMENT_DB=/tmp/auction-demo/demo.db && mkdir -p /tmp/auction-demo
python seed.py
python serve.py
```

Open the big screen on the projector and the auctioneer's page on the laptop. Log two classmates in as captains. Try the room's Wi-Fi first, because many college networks stop devices from reaching each other. A phone hotspot is a good backup.

1. **Introduction (1 minute).** "Our project runs a college football tournament. Captains buy players in a live auction from their phones, and then the site keeps the fixtures and the points table."
2. **Live auction (3 minutes).** Choose a position to draw a random player, and point out that phones can't bid yet. Press Start. Let both captains bid: the logo, colour and price change, and the timer goes to 15. Pause and resume. Let it run out, then press Sold.
3. **After the auction (1 minute).** Show Squads. Make the fixtures, enter a score and show the points table change.
4. **Terminal (1 minute).** In a second terminal, set the same `TOURNAMENT_DB` and run `python main.py`. Log in, add a player, and point out the `@timer` output and `match-case`.
5. **Code (2 minutes).** Show `place_bid()`, the points table query, `recursive_report()` and `models.py`.

## 8. Questions you may be asked

**What happens if two captains bid at the same moment?**
SQLite handles them one after the other. The first is accepted and the price goes up. The second now has the wrong amount, so it is refused and that phone shows the new price. A test sends six equal bids at once and checks that exactly one wins.

**Could someone cheat by changing the timer on their phone?**
No. The phone's timer is only for display. The server compares its own clock with the stored end time.

**Why not use WebSockets?**
They need an extra library and a different kind of server. Long polling gives the same result here with plain Flask. In our rehearsal on one computer, 95% of bids reached every waiting screen in under 30 milliseconds, with 30 spectators connected. Real Wi-Fi adds its own delay.

**Why no ORM or login library?**
To show the SQL, transactions and password handling ourselves.

**How do you prevent SQL injection?**
Values from users always go through `?` parameters. The few column names placed into SQL come from fixed lists in our code.

**How are passwords stored?**
Only as salted hashes, made with Werkzeug, which comes with Flask.

**Is it safe on the public internet?**
The public link uses HTTPS, and the login cookie is sent only over it. Five wrong passwords make that visitor wait a minute. The count is kept for each address and username together, so a stranger can't lock a captain out. Every bid and manager action is checked on the server.

**What if the laptop restarts during the auction?**
Every bid is already in the database, with the time the timer ends. Start the server again and the screens reconnect by themselves. If that takes longer than the time left, press Restart timer.

**What is the difference between aggregation and composition?**
A player exists without a team, so `Team` aggregates `Player`. A match belongs to one tournament and means nothing without it, so `Tournament` composes `Match`.
