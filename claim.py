#!/usr/bin/env python3
"""
Convenience CLI launcher for Commute & Broadband Claim Agent.
Run `python claim.py` for interactive mode, or pass flags.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def run_command(args: list[str]) -> int:
    python_bin = sys.executable
    return subprocess.call([python_bin] + args, cwd=str(PROJECT_ROOT))


def launch_web() -> int:
    python_bin = sys.executable
    print("\nStarting FastAPI backend on http://localhost:8000 ...")
    print("Run `cd frontend && npm run dev` in a second terminal for the React UI (http://localhost:5173).")
    print("Press Ctrl+C to stop.\n")
    return subprocess.call(
        [python_bin, "-m", "uvicorn", "src.api:app", "--reload", "--port", "8000"],
        cwd=str(PROJECT_ROOT),
    )


def test_imap_cli() -> None:
    from src.fetcher import test_imap_connection
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

    host = os.environ.get("IMAP_HOST", "imap.gmail.com")
    user = os.environ.get("IMAP_USER", "")
    pwd = os.environ.get("IMAP_APP_PASSWORD", "")
    print(f"\nTesting connection to {host} for '{user}'...")
    ok, msg = test_imap_connection(host, user, pwd)
    if ok:
        print(f"✅ {msg}\n")
    else:
        print(f"❌ {msg}\n")


def show_cli_logs() -> None:
    from src.logger import get_recent_lifecycle_runs, read_module_log
    print("\n" + "=" * 75)
    print("  Execution History & Audit Trail")
    print("=" * 75)
    recent = get_recent_lifecycle_runs(limit=10)
    if not recent:
        print("  No execution runs found yet.\n")
    else:
        print(f"  {'RUN ID':<30} | {'STATUS':<7} | {'SRC':<5} | {'ITEMS':<5} | {'TIME'}")
        print("  " + "-" * 73)
        for r in recent:
            print(f"  {r.get('run_id',''):<30} | {r.get('status',''):<7} | {r.get('source',''):<5} | {r.get('items_count',0):<5} | {r.get('start_time','')}")
        print()

    print("--- Latest Audit Log Entries ---")
    audit_tail = read_module_log("audit", max_lines=25)
    print(audit_tail)
    print("=" * 75 + "\n")


def interactive_menu() -> None:
    print("\n" + "=" * 55)
    print("  Reimbursement Claim Assistant & Expense Analytics")
    print("=" * 55)
    print("  1. Process local receipts in 'data/' folder")
    print("  2. Sync last 15 days from Gmail (Google OAuth)")
    print("  3. Launch Web Dashboard (Browser)")
    print("  4. View Execution History & Audit Logs")
    print("  5. Exit")
    print("-" * 55)

    try:
        choice = input("Select an option [1-5]: ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\nExiting.")
        return

    if choice == "1":
        print("\nProcessing local receipts in 'data/'...")
        run_command(["-m", "src.main", "--start-date", "2020-01-01", "--end-date", date.today().isoformat(), "--local-dir", "data"])
    elif choice == "2":
        from src.gmail_oauth import (
            authenticate_interactive,
            is_authenticated as is_google_authenticated,
            is_oauth_configured,
        )
        if not is_google_authenticated() and is_oauth_configured():
            print("\n🔒 Google account is not connected yet.")
            try:
                ans = input("Would you like to connect your Google account now? [Y/n]: ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                ans = "n"
            if ans in ("", "y", "yes"):
                ok = authenticate_interactive()
                if not ok:
                    print("❌ Authentication not completed. Returning to menu.\n")
                    return
            else:
                print("Skipping Google sign-in.")
                return

        print("\nSyncing last 15 days from Gmail...")
        run_command(["-m", "src.main", "--last-days", "15"])
    elif choice == "3":
        launch_web()
    elif choice == "4":
        show_cli_logs()
    elif choice in ("5", "q", "exit"):
        print("Goodbye!")
    else:
        print("Invalid choice.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reimbursement Claim Assistant Launcher")
    parser.add_argument("--web", action="store_true", help="Launch the Web Interface")
    parser.add_argument("--local", action="store_true", help="Process local PDFs in data/")
    parser.add_argument("--days", type=int, default=None, help="Fetch from Gmail for last N days")
    parser.add_argument("--test-imap", action="store_true", help="Test IMAP / 2FA connection")
    parser.add_argument("--logs", action="store_true", help="View recent execution runs and audit logs")

    args, unknown = parser.parse_known_args()

    if args.web:
        launch_web()
    elif args.logs:
        show_cli_logs()
    elif args.test_imap:
        test_imap_cli()
    elif args.local:
        run_command(["-m", "src.main", "--start-date", "2020-01-01", "--end-date", date.today().isoformat(), "--local-dir", "data"] + unknown)
    elif args.days is not None:
        run_command(["-m", "src.main", "--last-days", str(args.days)] + unknown)
    elif unknown:
        run_command(["-m", "src.main"] + unknown)
    else:
        interactive_menu()


if __name__ == "__main__":
    main()
