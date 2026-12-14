"""CLI entry point.

    python main.py                      # mock Wiz data, emails saved to ./outbox
    python main.py --min-severity CRITICAL
    python main.py --reset              # forget which issues were already emailed
"""

import argparse
import logging
from pathlib import Path

from dotenv import load_dotenv

from wiz_agent import Toolbox, run_agent
from wiz_agent import emailer, wiz_client


def main():
    load_dotenv()
    p = argparse.ArgumentParser(description="AI agent that emails owners about high-risk Wiz AI issues")
    p.add_argument("--min-severity", default="HIGH", choices=["MEDIUM", "HIGH", "CRITICAL"])
    p.add_argument("--max-emails", type=int, default=10)
    p.add_argument("--state-file", default=".notified.json")
    p.add_argument("--reset", action="store_true", help="clear the already-notified list first")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()

    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(message)s")
    if a.reset:
        Path(a.state_file).unlink(missing_ok=True)

    wiz = wiz_client.from_env()
    sender = emailer.from_env()
    print(f"Wiz source: {type(wiz).__name__} | email: {type(sender).__name__}\n")

    tb = Toolbox(wiz, sender, state_file=a.state_file, max_emails=a.max_emails)
    summary = run_agent(tb, min_severity=a.min_severity)

    print(summary)
    print(f"\nEmails sent this run: {len(tb.sent)}")
    for s in tb.sent:
        print(f"  {s['issue_id']} -> {s['to']}: {s['subject']}")


if __name__ == "__main__":
    main()
