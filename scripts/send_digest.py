import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.routes.digest import (
    _get_config,
    build_digest_data,
    render_digest_html,
    render_digest_text,
    send_email_digest,
    send_slack_digest,
)


def main():
    force = "--force" in sys.argv

    try:
        cfg = _get_config()
    except Exception:
        cfg = {}

    frequency = cfg.get("frequency", "daily")
    if not force and frequency == "weekly" and date.today().weekday() != 0:
        print(
            f"Weekly digest only sends on Mondays. Today is {date.today().strftime('%A')}."
        )
        print("Use --force to send anyway.")
        return

    print("Building digest...")
    data = build_digest_data()
    text = render_digest_text(data)
    html = render_digest_html(data)

    print(text)
    print()

    sent_any = False

    if cfg.get("email_enabled") and cfg.get("email_to"):
        print(f"Sending email to {cfg['email_to']}...")
        try:
            ok = send_email_digest(
                cfg["email_to"],
                f"Audience Intelligence Digest -- {data['date']}",
                html,
                text,
            )
            print(f"Email: {'sent' if ok else 'skipped (no SMTP_HOST)'}")
            sent_any = sent_any or ok
        except Exception as e:
            print(f"Email error: {e}")

    webhook = cfg.get("slack_webhook_url") or os.getenv("SLACK_WEBHOOK_URL", "")
    if cfg.get("slack_enabled") and webhook:
        print("Sending to Slack...")
        try:
            ok = send_slack_digest(webhook, text)
            print(f"Slack: {'sent' if ok else 'failed'}")
            sent_any = sent_any or ok
        except Exception as e:
            print(f"Slack error: {e}")

    if not sent_any:
        print("No delivery channels configured or available.")
        print(
            "Configure email/Slack in the Digest settings page, or set SMTP_HOST / SLACK_WEBHOOK_URL in .env"
        )


if __name__ == "__main__":
    main()
