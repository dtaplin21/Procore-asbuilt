#!/usr/bin/env python3
"""Send one notification through Gmail SMTP.

This does not use the Gmail MCP session. That session stores an access token
that expires in one hour and has no refresh token.

Credentials live outside the repo, in ~/.grok/gmail-notify.env (mode 600):

    GMAIL_ADDRESS=you@example.com
    GMAIL_APP_PASSWORD=the16charapppassword
    GMAIL_NOTIFY_TO=you@example.com

Environment variables override the file. Use a Google app password, not the
account password. Never commit either value.
"""

from __future__ import annotations

import argparse
import os
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

DEFAULT_ENV = Path.home() / ".grok" / "gmail-notify.env"


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a Gmail SMTP notification")
    parser.add_argument("--subject", required=True)
    parser.add_argument("--body", help="Message body")
    parser.add_argument("--body-file", help="Body file, or - for stdin")
    parser.add_argument(
        "--env-file",
        default=os.environ.get("GMAIL_NOTIFY_ENV", str(DEFAULT_ENV)),
    )
    args = parser.parse_args()
    load_env(Path(args.env_file).expanduser())

    address = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    recipient = os.environ.get("GMAIL_NOTIFY_TO", address).strip()
    if not address or not password or not recipient:
        print(
            "Missing GMAIL_ADDRESS, GMAIL_APP_PASSWORD, or GMAIL_NOTIFY_TO "
            f"in {args.env_file} or the environment.",
            file=sys.stderr,
        )
        return 2
    if args.body is not None and args.body_file:
        print("Pass only one of --body and --body-file.", file=sys.stderr)
        return 2
    if args.body_file == "-":
        body = sys.stdin.read()
    elif args.body_file:
        body = Path(args.body_file).read_text()
    elif args.body is not None:
        body = args.body
    else:
        body = sys.stdin.read()

    message = EmailMessage()
    message["From"] = address
    message["To"] = recipient
    message["Subject"] = args.subject
    message.set_content(body or "(no details)")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(address, password)
        smtp.send_message(message)
    print(f"Sent to {recipient}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
