"""Safety on the public internet: login limits, HTTPS and the public link."""

import gzip
import http.client
import http.server
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

import app as site
import auth
from conftest import ROOT


@pytest.fixture(autouse=True)
def no_old_attempts():
    auth.forget_attempts()
    yield
    auth.forget_attempts()


def try_login(client, password, username="captain-A", ip="203.0.113.5"):
    form = {"username": username, "password": password}
    return client.post("/login", data=form, environ_overrides={"REMOTE_ADDR": ip}).status_code


def test_guessing_passwords_is_stopped(web, monkeypatch):
    client = web()
    assert [try_login(client, "wrong") for _ in range(5)] == [401] * 5
    assert try_login(client, "secret-pass") == 429  # even the right one waits
    assert try_login(client, "secret-pass", username="CAPTAIN-a ") == 429  # same login, spelled differently
    assert try_login(web(), "secret-pass", ip="203.0.113.6") == 302  # the captain's own phone still gets in
    assert try_login(web(), "secret-pass", username="captain-B") == 302
    later = time.monotonic() + auth.WAIT_AFTER_FAILURES + 1
    monkeypatch.setattr(auth.time, "monotonic", lambda: later)
    assert try_login(client, "secret-pass") == 302


def test_a_correct_login_clears_earlier_mistakes(web):
    for _ in range(3):
        assert [try_login(web(), "wrong") for _ in range(4)] == [401] * 4
        assert try_login(web(), "secret-pass") == 302


def test_guesses_sent_together_count_too(web):
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(try_login(web(), "wrong"))) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert codes.count(401) == 5 and codes.count(429) == 7


def test_one_ipv6_home_counts_as_one_visitor(web):
    codes = [try_login(web(), "wrong", ip=f"2001:db8:1:2::{i}") for i in range(1, 8)]
    assert codes.count(429) == 2


def test_login_cookie_is_secure_only_on_https(web):
    form = {"username": "captain-A", "password": "secret-pass"}
    assert "Secure" in web().post("/login", data=form, base_url="https://x.example").headers["Set-Cookie"]
    assert "Secure" not in web().post("/login", data=form, base_url="http://192.168.1.4").headers["Set-Cookie"]


def test_plain_link_moves_to_https(web):
    reply = web().get("/follow?a=1", base_url="http://x.example", headers={"Cf-Ray": "1"})
    assert reply.status_code == 308 and reply.location == "https://x.example/follow?a=1"
    assert web().get("/follow", base_url="http://192.168.1.4").status_code == 200


def test_qr_uses_the_public_link(web, monkeypatch):
    monkeypatch.setitem(site.app.config, "PUBLIC_URL", "https://some-words.trycloudflare.com")
    page = web().get("/screen", base_url="http://localhost:8000").get_data(as_text=True)
    assert 'data-address="https://some-words.trycloudflare.com/"' in page


@pytest.fixture
def names():
    """A stand-in for Cloudflare's name service: the new link is unknown twice, then known."""
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            body = json.dumps({"Status": 0, "Answer": [{}]} if len(asked) > 2 else {"Status": 3}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asked.append(f"http://127.0.0.1:{server.server_port}/dns-query")
    yield asked
    server.shutdown()


def start(tmp_path, script, names="http://127.0.0.1:9/"):
    """Run serve.py --public with a stand-in for cloudflared."""
    tool = tmp_path / "bin" / "cloudflared"
    tool.parent.mkdir()
    tool.write_text(f"#!{sys.executable}\n{script}")
    tool.chmod(0o755)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "PORT": str(port), "PATH": str(tool.parent), "PYTHONUNBUFFERED": "1", "LINK_DNS": names,
           "TOURNAMENT_DB": str(tmp_path / "serve.db")}
    command = [sys.executable, "serve.py", "--public"]
    return port, subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_public_start_prints_the_link_and_stops_it_again(tmp_path, names):
    script = (
        "import os, sys, time\n"
        f"open({str(tmp_path / 'pid')!r}, 'w').write(str(os.getpid()) + ' ' + ' '.join(sys.argv[1:]))\n"
        "print('INF |  https://some-test-words.trycloudflare.com  |', file=sys.stderr, flush=True)\n"
        "time.sleep(60)\n"
    )
    port, server = start(tmp_path, script, names[0])
    try:
        for _ in range(100):
            try:
                link = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                link.request("GET", "/screen", headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.9"})
                page = link.getresponse().read().decode()
                break
            except OSError:
                time.sleep(0.1)
        assert "https://some-test-words.trycloudflare.com/" in page
    finally:
        server.send_signal(signal.SIGTERM)
        out = server.communicate(timeout=10)[0]
    assert "https://some-test-words.trycloudflare.com" in out and "has stopped" not in out
    assert "name=some-test-words.trycloudflare.com" in names[-1] and len(names) == 3  # shown only once it exists
    pid, arguments = (tmp_path / "pid").read_text().split(" ", 1)
    assert f"http://127.0.0.1:{port}" in arguments
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid), 0)


def test_public_start_explains_a_failure(tmp_path):
    _, server = start(tmp_path, "import sys\nprint('ERR no internet', file=sys.stderr)\nsys.exit(1)\n")
    out = server.communicate(timeout=20)[0]
    assert server.returncode != 0 and "no internet" in out and "Traceback" not in out


def test_live_updates_are_sent_small(web):
    plain = web().get("/api/state")
    small = web().get("/api/state", headers={"Accept-Encoding": "gzip, deflate, br"})
    assert "Content-Encoding" not in plain.headers and plain.headers["Vary"].count("Accept-Encoding") == 1
    assert small.headers["Content-Encoding"] == "gzip"
    assert int(small.headers["Content-Length"]) == len(small.data) < len(plain.data) * 0.6
    assert json.loads(gzip.decompress(small.data))["version"] == plain.get_json()["version"]


def test_no_change_reply_stays_empty(web):
    client = web()
    version = client.get("/api/state").get_json()["version"]
    reply = client.get(f"/api/state?v={version}", headers={"Accept-Encoding": "gzip"})
    assert reply.status_code == 204 and reply.data == b"" and "Content-Encoding" not in reply.headers


def test_too_many_new_links_is_explained(tmp_path):
    script = "import sys\nprint('quick tunnel provisioning failed with status 429', file=sys.stderr)\nsys.exit(1)\n"
    _, server = start(tmp_path, script)
    out = server.communicate(timeout=20)[0]
    assert server.returncode != 0 and "too many new links" in out and "Wi-Fi" in out
