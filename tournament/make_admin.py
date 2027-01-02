"""Create the auctioneer's login, or reset its password.

Run: python make_admin.py
"""

import getpass

import auth
import db


def main() -> None:
    """Ask for a username and password in the terminal."""
    db.init_db()
    username = input("Auctioneer username: ").strip()
    password = getpass.getpass(f"Password (at least {auth.MIN_PASSWORD} characters): ")
    if password != getpass.getpass("Password again: "):
        raise SystemExit("The passwords don't match. Nothing was saved.")
    problem = auth.account_error(username, password)
    if problem:
        raise SystemExit(problem)
    existing = auth.get_user(username)
    if existing and existing["role"] != "admin":
        raise SystemExit("That username belongs to a team captain. Choose another.")
    if existing:
        auth.set_password(username, password)
        print(f"New password saved for {username}.")
    else:
        auth.create_user(username, password, "admin")
        print(f"Auctioneer login created for {username}.")


if __name__ == "__main__":
    main()
