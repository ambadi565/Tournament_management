"""Command-line interface: run the tournament from a terminal instead of the website."""

import os
import sys

# Ensure local tournament directory is on path for relative execution
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import auth
import matches
import players
import reports
import standings
import teams
from auction import start_auction
from db import init_db
from decorators import admin_only, login_required
from utils import format_currency, print_separator


def display_menu() -> None:
    """Print the menu."""
    name = auth.current_user["name"] or "nobody logged in"
    print()
    print_separator()
    print(f"COLLEGE FOOTBALL AUCTION [{name}]")
    print_separator()
    print(" 1. Log in")
    print(" 2. Add a player (auctioneer)")
    print(" 3. Add a team (auctioneer)")
    print(" 4. Run the auction (auctioneer)")
    print(" 5. Teams and squads")
    print(" 6. Fixtures and results")
    print(" 7. Make fixtures (auctioneer)")
    print(" 8. Enter a score (auctioneer)")
    print(" 9. Points table")
    print("10. Export reports (auctioneer)")
    print(" 0. Exit")
    print_separator()


def show_teams() -> None:
    """Print every team, then every squad."""
    rows = teams.all_teams()
    if not rows:
        print("No teams yet.")
    for team in rows:
        print(f"{team['name']}: captain {team['captain']}, {team['size']} players, {format_currency(team['purse'])} left")
    # [Concept: Recursion] The report walks team -> players
    print("\n".join(reports.recursive_report(reports.squad_tree())))


def show_matches() -> None:
    """Print fixtures and results."""
    rows = matches.all_matches()
    if not rows:
        print("No fixtures yet.")
    for match_ in rows:
        score = f"{match_['score1']} - {match_['score2']}" if match_["played"] else "v"
        print(f"[{match_['id']}] {match_['match_date']}  {match_['team1']} {score} {match_['team2']}")


def show_table() -> None:
    """Print the points table."""
    # [Concept: Strings] f-string alignment
    print(f"{'Team':<24}{'P':>4}{'W':>4}{'D':>4}{'L':>4}{'GD':>5}{'Pts':>5}")
    for row in standings.table():
        print(
            f"{row['team']:<24}{row['played']:>4}{row['won']:>4}{row['drawn']:>4}"
            f"{row['lost']:>4}{row['gd']:>5}{row['points']:>5}"
        )


@login_required
@admin_only
def make_fixtures() -> None:
    """Create the round-robin fixture list."""
    print(matches.generate()[1])


@login_required
@admin_only
def export_reports() -> None:
    """Write the three report files."""
    for path in (reports.export_squads(), reports.export_table(), reports.export_json()):
        print(f"Saved {path}")


def main() -> None:
    """Set up the database and run the menu until the user leaves."""
    init_db()
    # [Concept: Loops] while True loop for the session
    while True:
        display_menu()
        try:
            choice = input("Choose 0 to 10: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            # [Concept: Transfer] break on exit signal
            break

        # [Concept: match-case] Python 3.10+ pattern matching on the menu choice
        match choice:
            case "1":
                auth.login()
            case "2":
                players.add_player()
            case "3":
                teams.create_team()
            case "4":
                start_auction()
            case "5":
                show_teams()
            case "6":
                show_matches()
            case "7":
                make_fixtures()
            case "8":
                matches.enter_result()
            case "9":
                show_table()
            case "10":
                export_reports()
            case "0":
                print("Goodbye!")
                break
            case _:
                print("Please choose a number from 0 to 10.")


if __name__ == "__main__":
    main()
