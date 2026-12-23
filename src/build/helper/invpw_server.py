#!/usr/bin/env python3
"""Serve one invisible-playwright browser and write its WebSocket endpoint to a file."""
import os
import sys
import time

from invisible_playwright import launch_server


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: invpw_server.py <endpoint-file>", file=sys.stderr)
        return 2
    endpoint_file = sys.argv[1]
    # Loopback only, on a random port and secret path (package defaults).
    with launch_server(headless=True, humanize=True) as server:
        partial = f"{endpoint_file}.tmp"
        with open(partial, "w") as f:
            f.write(server.ws_endpoint)
        os.replace(partial, endpoint_file)
        print("[+] invisible-playwright server ready", flush=True)
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    raise SystemExit(main())
