"""Apply the local SQLite schema. Does not contact any network service."""

from __future__ import annotations

import argparse

from backend.db import init_db


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Apply the local SQLite schema")
    parser.add_argument("--db", required=True, help="SQLite database file path")
    args = parser.parse_args(argv)
    init_db(args.db)
    print(f"schema applied: {args.db}")


if __name__ == "__main__":
    main()
