"""Run the site for the big screen and every phone.

Run: python serve.py             for phones on the same Wi-Fi
     python serve.py --public    for phones anywhere, through a free Cloudflare link
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request

from waitress import serve

import auth
from app import app, lan_ip

PORT: int = int(os.environ.get("PORT", "8000"))
LINK = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
LINK_SECONDS: float = 30.0
LINK_DNS: str = os.environ.get("LINK_DNS", "https://cloudflare-dns.com/dns-query")
closing = threading.Event()  # set when the site is stopped on purpose


def open_link() -> tuple[subprocess.Popen, str]:
    """Start cloudflared, which gives this computer a public https address."""
    tool = shutil.which("cloudflared")
    if tool is None:
        raise SystemExit(
            "The public link needs a small free program called cloudflared.\n"
            "On Arch or Omarchy, install it with: sudo pacman -S cloudflared"
        )
    process = subprocess.Popen(
        [tool, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace",
    )
    lines: list[str] = []
    found, address = threading.Event(), []

    def read() -> None:
        """Keep reading, so cloudflared never blocks, and notice when it stops."""
        for line in process.stderr:
            if not address:
                lines.append(line.rstrip())
                match = LINK.search(line)
                if match:
                    address.append(match.group())
                    found.set()
        if address and not closing.is_set():
            print("\n  The public link has stopped. Press Ctrl+C and run this again for a new one.\n", flush=True)
        found.set()

    threading.Thread(target=read, daemon=True).start()
    found.wait(LINK_SECONDS)
    if not address:
        process.terminate()
        if any("status 429" in line for line in lines):
            raise SystemExit(
                "Cloudflare says this network has asked for too many new links. Wait a while, then try again.\n"
                "Until then, python serve.py works for phones on the same Wi-Fi."
            )
        raise SystemExit("\n".join(["The public link couldn't be opened. cloudflared said:", *lines[-8:]]))
    return process, address[0]


def name_exists(address: str, seconds: float = 25.0) -> bool:
    """Wait until the internet knows the new link.

    A phone that opens it too early is told "no such site", and its network
    can remember that answer for a minute or more. So ask Cloudflare directly,
    not this network, and show the link only afterwards.
    """
    question = urllib.request.Request(
        f"{LINK_DNS}?name={address.removeprefix('https://')}&type=A", headers={"accept": "application/dns-json"}
    )
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(question, timeout=4) as reply:
                if json.load(reply).get("Answer"):
                    return True
        except (OSError, ValueError):
            pass
        time.sleep(1)
    return False


def main() -> None:
    """Print the addresses and serve until Ctrl+C."""
    public = "--public" in sys.argv[1:]
    link = None
    extra = {}
    if public:
        print("Opening the public link. This takes about 10 seconds...", flush=True)
        link, app.config["PUBLIC_URL"] = open_link()
        if not name_exists(app.config["PUBLIC_URL"]):
            print("  The link may need another minute before phones can open it.", flush=True)
        # Believe what cloudflared, on this computer, says about the visitor. Nobody else may.
        extra = {
            "trusted_proxy": "127.0.0.1", "trusted_proxy_count": 1,
            "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"},
        }
    print("\nCollege football auction")
    print(f"  On this computer:          http://localhost:{PORT}")
    if link:
        print(f"  Phones anywhere:           {app.config['PUBLIC_URL']}")
    print(f"  Phones on the same Wi-Fi:  http://{lan_ip()}:{PORT}")
    if link:
        print("  The public link is new each time you start, so keep this window open.")
    if not auth.has_admin():
        print("  No auctioneer login yet. Run: python make_admin.py")
    print("  Press Ctrl+C to stop.\n", flush=True)
    try:
        # Every waiting page holds one thread. api.py lets at most 100 wait, so 20 stay free for bids.
        # Local Wi-Fi keeps working beside the public link, in case the internet drops.
        serve(app, host="0.0.0.0", port=PORT, threads=120, connection_limit=500, **extra)
    finally:
        closing.set()
        if link:
            link.terminate()
            link.wait(5)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    main()
