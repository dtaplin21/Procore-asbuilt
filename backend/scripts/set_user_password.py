"""Set a first-party password for an existing user.

Usage (from ``backend/``)::

    NEW_USER_PASSWORD='...' ./venv/bin/python scripts/set_user_password.py --email user@example.com

Refuses ``APP_ENV=production`` unless ``--allow-production`` is passed.
The password is read from ``NEW_USER_PASSWORD`` and is never printed.
"""

from __future__ import annotations

import argparse
import os
import sys

_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from config import settings  # noqa: E402
from database import SessionLocal  # noqa: E402
from services.accounts import find_user_by_email, set_user_password  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Set a password for an existing user.")
    parser.add_argument("--email", required=True, help="Account email address.")
    parser.add_argument(
        "--allow-production",
        action="store_true",
        help="Allow running when APP_ENV is production.",
    )
    args = parser.parse_args()

    if settings.app_env == "production" and not args.allow_production:
        print(
            "Refusing to set a password: APP_ENV=production. "
            "Pass --allow-production only if you intend to change a production account.",
            file=sys.stderr,
        )
        sys.exit(1)

    password = os.environ.get("NEW_USER_PASSWORD") or ""
    if not password:
        print("Set NEW_USER_PASSWORD in the environment.", file=sys.stderr)
        sys.exit(1)

    db = SessionLocal()
    try:
        user = find_user_by_email(db, args.email)
        if user is None:
            print("No user exists for that email.", file=sys.stderr)
            sys.exit(1)
        set_user_password(db, user, password)
        print(f"Password updated for user id={int(user.id)}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
