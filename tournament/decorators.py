"""Decorators module for access control, performance timing, and audit logging."""

# [Concept: Modules] functools, time, datetime, os
import functools
import time
import os
from datetime import datetime
from typing import Any, Callable, Optional

from flask import flash, g, redirect, session, url_for

import auth
import db


def get_current_user_info() -> tuple[str, str]:
    """Retrieve current CLI user information.

    Returns:
        tuple[str, str]: (username, role)
    """
    return auth.current_user["name"] or "anonymous", auth.current_user["role"] or "none"


# [Concept: Decorators] Access control decorator for CLI authentication
def login_required(func: Callable[..., Any]) -> Callable[..., Any]:
    """Ensure the user is logged in before executing a CLI action.

    Args:
        func: The function to decorate.

    Returns:
        Wrapped function checking current_user status.
    """
    # [Concept: *args and **kwargs] Arbitrary arguments forwarding
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not auth.current_user["name"]:
            print("Log in first.")
            return None
        return func(*args, **kwargs)

    return wrapper


# [Concept: Decorators] Role-based authorization decorator for CLI
def admin_only(func: Callable[..., Any]) -> Callable[..., Any]:
    """Ensure the user has an admin role before executing a CLI action.

    Args:
        func: The function to decorate.

    Returns:
        Wrapped function checking admin role.
    """
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if auth.current_user["role"] != "admin":
            print("Only the auction manager can do that.")
            return None
        return func(*args, **kwargs)

    return wrapper


# [Concept: Decorators] Action logger decorator recording execution to actions.log
def log_action(func: Callable[..., Any]) -> Callable[..., Any]:
    """Log function execution to actions.log with timestamp, user, and function name.

    Args:
        func: The function to decorate.

    Returns:
        Wrapped function that records audit trail.
    """
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        username, _ = get_current_user_info()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"{now_str} | {username} | {func.__name__}\n"
        log_path = os.path.join(db.DATA_DIR, "actions.log")
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(log_entry)
        except OSError as e:
            print(f"Failed to write to actions.log: {e}")
        return func(*args, **kwargs)

    return wrapper


# [Concept: Decorators] Performance timing decorator
def timer(func: Callable[..., Any]) -> Callable[..., Any]:
    """Measure and print the execution time of a function to standard output.

    Args:
        func: The function to decorate.

    Returns:
        Wrapped function printing elapsed time.
    """
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        start_time = time.time()
        result = func(*args, **kwargs)
        elapsed = time.time() - start_time
        print(f"[{func.__name__}] executed in {elapsed:.4f}s")
        return result

    return wrapper


def web_user() -> Optional[dict[str, Any]]:
    """Return the person logged in to the website, checked against the database once per request."""
    if "user" not in g:
        username = session.get("username")
        valid = bool(username) and session.get("mark") == auth.session_mark(username)
        g.user = auth.get_user(username) if valid else None
    return g.user


# [Concept: Decorators] Decorator factory: checks the website login and, if given, the role
def web_login_required(role: Optional[str] = None) -> Callable[..., Any]:
    """Allow a page only to people who are logged in, and only with the given role."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = web_user()
            if user is None:
                flash("Log in to open that page.", "info")
                return redirect(url_for("login"))
            if role and user["role"] != role:
                flash("Your login can't open that page.", "error")
                return redirect(url_for("index"))
            return func(*args, **kwargs)

        return wrapper

    return decorator


web_admin_only = web_login_required("admin")
web_captain_only = web_login_required("captain")
