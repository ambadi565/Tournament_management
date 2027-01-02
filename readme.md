# College Football Auction

A website for one inter-college football tournament. Captains bid for players from their phones, everyone watches on a big screen, and the site then keeps the squads, fixtures and points table. It is written in Python with Flask and SQLite. It runs on your laptop, on local Wi-Fi without internet or through a free public link.

## Set up once

You need Python 3.10 or newer.

```bash
cd tournament
python -m venv ../.venv
source ../.venv/bin/activate
pip install -r requirements.txt
python make_admin.py
```

`make_admin.py` asks for the auctioneer's username and password. Run it again to reset a forgotten password.

## Start the site

```bash
python serve.py
```

It prints two addresses: one for this computer, and one for phones on the same Wi-Fi. If phones can't open it, allow port 8000 in this computer's firewall, and check that the Wi-Fi lets devices reach each other. Many college networks don't; a phone hotspot works.

### Let phones join from anywhere

This gives the site a public address, so captains can use mobile data or any Wi-Fi. It is free and needs no account. Install the helper program once (on Arch or Omarchy):

```bash
sudo pacman -S cloudflared
```

Then start the site like this instead:

```bash
python serve.py --public
```

It prints a link ending in `trycloudflare.com`. Share that link, or open the big screen and let people scan the QR code.

- **The link changes every time you start.** Start it before people arrive and leave that window open. Don't restart it again and again: Cloudflare refuses new links for a while after about ten in a short time.
- Keep the laptop plugged in, turn off sleep, and don't close the lid. The site is only online while the laptop is.
- Bids are instant on local Wi-Fi. Through the link they take longer, depending on the laptop's internet. A cable or a strong hotspot is better than busy college Wi-Fi.
- The laptop needs steady internet. If it drops, phones on the same Wi-Fi can use the other address that is printed. They need to log in again there, and no bids are lost.
- Anyone with the link can watch, but only people with a login can bid. After 5 wrong passwords, that visitor waits a minute. Still, give captains passwords that are hard to guess.
- Cloudflare offers these links without a guarantee, for up to 200 requests at once. Do a practice run through the link before the day.

### Try it with sample data

To try the site with 6 made-up teams and 40 players, use a separate database so your real one stays clean:

```bash
export TOURNAMENT_DB=/tmp/auction-demo/demo.db && mkdir -p /tmp/auction-demo && python seed.py && python serve.py
```

## Before the auction

1. Log in as the auctioneer and open **Setup**. Choose the budget, base price, squad sizes and timer.
2. Add the **Teams**. Each team gets a colour, a logo, a captain, and a login for the captain.
3. Add the **Players**, one at a time (name, position and photo) or all together from a CSV file with the headings name, position and photo. Choose the pictures (JPG, PNG or WebP) in the same form: each goes to the player whose photo column has its file name, or to the player it is named after. The photo column can also hold the picture itself as base64. **Download as one file with the photos inside** makes such a file from a sheet and its pictures; don't open and save that one in Excel, which cuts long cells short. Positions are GK, RB, CB, LB, CDM, CM, CAM, RW, LW and CF.
4. Do a practice run on the real Wi-Fi with every captain's phone. Afterwards use **Start the auction again** on Setup to erase it.

## During the auction

- Show **Big screen** on the projector. It has a QR code for phones.
- Captains log in on their phones and see **Bid** and **No**. Ask them to set their screen timeout to its longest first, because a sleeping phone shows nothing. Everyone else can watch without a login.
- The auctioneer chooses goalkeepers, defenders (RB, CB, LB), midfielders (CDM, CM, CAM) or attackers (RW, LW, CF). Only players from that group come up, in random order, until none are left. Then the auctioneer chooses the next group.
- With a player on screen, the auctioneer presses **Start**. That opens bidding for every team and starts a 30-second timer.
- Every bid sets the timer to 15 seconds. The auctioneer can pause and resume at any time.
- When time is up, the auctioneer presses **Sold** or **Unsold**. Either can be undone until the next player is shown.
- Unsold players can come back in another round.

Bids go up by 20 below 200, by 40 from 200, by 60 from 400, by 80 from 600 and by 100 from 800. The first bid is one step above the base price: with a base price of 100, bids go 120, 140, 160, 180, 200, 240 and so on. The site stops a team from bidding money it needs to fill its smallest allowed squad. Under the Bid button, captains see the next bid after theirs, what they would have left, and their limit for that player. Below that is their six-player lineup: one goalkeeper, two defenders, two midfielders, and one attacker, with what is still missing and how many are left to buy.

| Key | Action |
| --- | --- |
| Space | Start, pause or resume |
| S / U | Sold / Unsold, once time is up |
| Z | Undo the last bid |
| R | Restart the timer |
| N | Next player in the same position |

## After the auction

**Squads** can be printed or downloaded for Excel. **Matches** makes the fixtures, takes the scores and keeps the points table.

## Your data

Everything is in `tournament/tournament.db`, with pictures in `tournament/uploads/`. Copy both to make a backup. They are not saved in Git.

## Other commands

| Command | What it does |
| --- | --- |
| `python main.py` | The same tournament from a terminal menu |
| `pip install -r requirements-dev.txt`, then `python -m pytest ../tests` | Runs the tests |
| `python ../tests/rehearsal.py` | Measures bid speed with 7 captains and 30 spectators |

`PRESENTATION_GUIDE.md` explains how the code works and where each course concept is used.
