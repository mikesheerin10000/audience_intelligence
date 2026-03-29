import os

from api.routes.digest import (
    _get_config,
    build_digest_data,
    render_digest_html,
    render_digest_text,
    send_email_digest,
    send_slack_digest,
)


def main():
    try:
        cfg = _get_config()
    except Exception:
        cfg = {}

    print("Building digest...")
    data = build_digest_data()
    text = render_digest_text(data)
    html = render_digest_html(data)

    print(text)
    print()

    sent_any = False

    email_to = os.getenv("DIGEST_EMAIL_TO", "").strip()
    if email_to:
        print(f"Sending email to {email_to}...")
        try:
            ok = send_email_digest(
                email_to,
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
            "This script is operator/test-only. Set DIGEST_EMAIL_TO for a one-off email send, or use the in-app Notifications page for per-user email preferences."
        )


if __name__ == "__main__":
    main()
