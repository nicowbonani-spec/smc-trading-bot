"""Start the dashboard.

    python scripts/run_dashboard.py                    # http://127.0.0.1:8050, only this computer
    python scripts/run_dashboard.py --host 100.x.y.z   # your Tailscale address, for the phone

Never use --host 0.0.0.0 on the VPS: that would put the dashboard on the open
internet. The script refuses it.
"""
from __future__ import annotations

import argparse
import ipaddress
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from smcbot.dashboard.app import create_app  # noqa: E402
from smcbot.live.envfile import load_env  # noqa: E402


def private_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    tailscale = ipaddress.ip_network("100.64.0.0/10")
    return ip.is_loopback or ip in tailscale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--db", default="data/live.db")
    args = ap.parse_args()
    if not private_host(args.host):
        sys.exit("Nur 127.0.0.1 oder eine Tailscale-Adresse (100.64.x.x bis 100.127.x.x) erlaubt.")
    env = load_env()
    if not env.get("DASHBOARD_PASSWORD_HASH"):
        sys.exit("Kein Passwort gesetzt. Zuerst: python scripts/make_password_hash.py")
    app = create_app(args.db, env["DASHBOARD_PASSWORD_HASH"], env["DASHBOARD_SECRET"])
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
