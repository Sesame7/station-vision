"""Minimal offline entry point for a portable Windows folder."""

import argparse

from station.options import configure_console
from station.tuning import serve

if __name__ == "__main__":
    configure_console()
    parser = argparse.ArgumentParser(description="Station Vision · 离线调参")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    serve(0, open_browser=not args.no_browser)
