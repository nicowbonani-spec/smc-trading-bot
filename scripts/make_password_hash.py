"""Create the dashboard login and write it into .env (never into git).

    python scripts/make_password_hash.py

Asks for a password twice and writes DASHBOARD_PASSWORD_HASH and a random
DASHBOARD_SECRET into .env. The password itself is not stored anywhere.
"""
from __future__ import annotations

import getpass
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.dashboard.auth import hash_password  # noqa: E402


def main():
    pw = getpass.getpass("Neues Dashboard-Passwort (mind. 12 Zeichen): ")
    if len(pw) < 12:
        sys.exit("Zu kurz: mindestens 12 Zeichen.")
    if getpass.getpass("Nochmal: ") != pw:
        sys.exit("Die beiden Eingaben sind verschieden.")
    env = Path(".env")
    lines = [l for l in (env.read_text(encoding="utf-8").splitlines() if env.exists() else [])
             if not l.startswith(("DASHBOARD_PASSWORD_HASH=", "DASHBOARD_SECRET="))]
    lines += [f"DASHBOARD_PASSWORD_HASH={hash_password(pw)}", f"DASHBOARD_SECRET={secrets.token_hex(32)}"]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Gespeichert in .env. Starten mit: python scripts/run_dashboard.py")


if __name__ == "__main__":
    main()
