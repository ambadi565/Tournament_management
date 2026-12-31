"""A practice auction on the real server: 7 captains, a manager, a big screen and 30 spectators.

Measures how long a bid takes to reach every waiting screen. Uses its own temporary database.
Run: python tests/rehearsal.py   (about 20 seconds)
"""

import http.client
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tournament")
BIDS, CAPTAINS, SPECTATORS, LIMIT_MS = 60, 7, 30, 200
PASSWORD = "rehearsal-pass"


class Browser:
    """One device with its own connection and login."""

    def __init__(self, port, username=None):
        self.link, self.cookie = http.client.HTTPConnection("127.0.0.1", port, timeout=15), ""
        if username:
            form = urlencode({"username": username, "password": PASSWORD})
            reply = self.ask("POST", "/login", form, "application/x-www-form-urlencoded")
            assert reply[0] == 302, reply
            self.cookie = reply[2].split(";")[0]

    def ask(self, method, path, body=None, kind="application/json"):
        self.link.request(method, path, body, {"Content-Type": kind, "Cookie": self.cookie})
        reply = self.link.getresponse()
        return reply.status, reply.read(), reply.getheader("Set-Cookie") or ""

    def state(self, query=""):
        status, body, _ = self.ask("GET", "/api/state" + query)
        return json.loads(body) if status == 200 else None

    def act(self, action, **details):
        status, body, _ = self.ask("POST", "/api/" + action, json.dumps(details))
        assert status == 200, (action, status, body[:300])
        return json.loads(body)["state"]


def main():
    with tempfile.TemporaryDirectory(prefix="rehearsal-") as folder:
        rehearse(folder)


def rehearse(folder):
    os.environ.update(TOURNAMENT_DB=os.path.join(folder, "rehearsal.db"), SECRET_KEY="rehearsal")
    sys.path.insert(0, ROOT)
    import auth, db, players, teams  # noqa: E401

    db.init_db()
    auth.create_user("boss", PASSWORD, "admin")
    for i, colour in enumerate(list(teams.COLOURS)[:CAPTAINS]):
        assert teams.create(f"Team {i}", colour, {"name": f"Captain {i}", "position": "Centre back"}, f"cap{i}", PASSWORD)[0]
    for i in range(BIDS // 6):
        assert players.add({"name": f"Player {i}", "position": "Centre forward"})[0]

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([sys.executable, "serve.py"], cwd=ROOT, env={**os.environ, "PORT": str(port)},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        run(port)
    finally:
        server.terminate()
        server.wait(10)


def run(port):
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            break
        except OSError:
            time.sleep(0.1)
    boss = Browser(port, "boss")
    captains = [Browser(port, f"cap{i}") for i in range(CAPTAINS)]
    waiting = [Browser(port, f"cap{i}") for i in range(CAPTAINS)] + [Browser(port, "boss"), Browser(port)]
    seen, polls, problems, stop = [dict() for _ in waiting], [], [], threading.Event()

    def listen(browser, log):
        try:
            version = browser.state()["version"]
            while not stop.is_set():
                new = browser.state(f"?v={version}&wait=1")
                if new:
                    version = new["version"]
                    log[version] = time.perf_counter()
        except Exception as error:  # any broken page is a failed rehearsal
            problems.append(repr(error))

    def follow(delay):
        try:
            browser = Browser(port)
            stop.wait(delay)
            version = browser.state()["version"]
            while not stop.wait(2):
                started = time.perf_counter()
                new = browser.state(f"?v={version}")
                polls.append((time.perf_counter() - started) * 1000)
                version = new["version"] if new else version
        except Exception as error:
            problems.append(repr(error))

    threads = [threading.Thread(target=listen, args=pair) for pair in zip(waiting, seen)]
    threads += [threading.Thread(target=follow, args=(i * 2 / SPECTATORS,)) for i in range(SPECTATORS)]
    for thread in threads:
        thread.start()
    time.sleep(1)

    sent, state = {}, boss.act("manager/next", player_id=None, position="Centre forward")
    for n in range(BIDS):
        if n % 6 == 0:
            if n:  # clear the bids rather than wait 15 seconds for a sale
                for _ in range(6):
                    state = boss.act("manager/undo", player_id=state["player"]["id"], amount=state["price"])
            else:
                state = boss.act("manager/start", player_id=state["player"]["id"])
        started = time.perf_counter()
        state = captains[(n + n // 6) % CAPTAINS].act("bid", player_id=state["player"]["id"], amount=state["next_bid"])
        assert 14500 <= state["remaining_ms"] <= 15000, state["remaining_ms"]
        sent[state["version"]] = started
        time.sleep(0.15)
    time.sleep(0.5)
    stop.set()
    for thread in threads:
        thread.join(12)

    delays = [(log[v] - t) * 1000 for v, t in sent.items() for log in seen if v in log]
    missed = len(sent) * len(waiting) - len(delays)
    delays.sort()
    p95 = delays[int(len(delays) * 0.95)]
    print(f"{len(sent)} bids to {len(waiting)} waiting screens, with {SPECTATORS} spectators ({len(polls)} polls)")
    print(f"Bid to screen: half within {statistics.median(delays):.0f} ms, 95% within {p95:.0f} ms, slowest {delays[-1]:.0f} ms")
    print(f"Updates missed: {missed}. Problems: {problems or 'none'}")
    if missed or problems or p95 >= LIMIT_MS:
        raise SystemExit("FAILED")
    print("PASSED")


if __name__ == "__main__":
    main()
