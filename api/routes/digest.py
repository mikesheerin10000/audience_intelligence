from __future__ import annotations

import html
import json
import logging
import os
import smtplib
from datetime import date, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from api.auth import service as auth_service
from api.auth.dependencies import require_current_user
from api.helpers import _safe_query, _safe_write

logger = logging.getLogger(__name__)

router = APIRouter()


def _get_config() -> dict:
    rows = _safe_query(
        "SELECT config_value FROM app_config WHERE config_key = 'digest_settings' LIMIT 1"
    )
    if rows:
        return json.loads(rows[0]["config_value"])
    return {}


def _save_config(cfg: dict):
    _safe_write(
        """
        INSERT INTO app_config (config_key, config_value, updated_at)
        VALUES ('digest_settings', %s, NOW())
        ON CONFLICT (config_key) DO UPDATE
        SET config_value = EXCLUDED.config_value, updated_at = NOW()
        """,
        [json.dumps(cfg)],
    )


@router.get("/api/digest/config")
def get_digest_config(request: Request):
    current_user = require_current_user(request)
    return auth_service.get_user_notification_settings(int(current_user["id"]))


class DigestConfigUpdate(BaseModel):
    email_address: str = ""
    digest_email_enabled: bool = False
    alert_email_enabled: bool = False
    slack_enabled: bool | None = None
    slack_webhook_url: str | None = None
    frequency: str = "daily"


@router.post("/api/digest/config")
def update_digest_config(payload: DigestConfigUpdate, request: Request):
    current_user = require_current_user(request)
    try:
        existing = _get_config()
    except Exception:
        logger.warning("Failed to load existing digest config for merge", exc_info=True)
        existing = {}
    fields_set = getattr(payload, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(payload, "__fields_set__", set())
    fields_set = set(fields_set or ())
    slack_enabled = (
        payload.slack_enabled
        if "slack_enabled" in fields_set
        else existing.get("slack_enabled", False)
    )
    if "slack_webhook_url" in fields_set:
        if payload.slack_webhook_url is None:
            webhook = str(existing.get("slack_webhook_url", "") or "").strip()
        else:
            webhook = str(payload.slack_webhook_url).strip()
    else:
        webhook = str(existing.get("slack_webhook_url", "") or "").strip()
    if webhook and not webhook.startswith("https://"):
        raise HTTPException(
            status_code=422, detail="Slack webhook URL must start with https://"
        )
    slack_cfg = {
        "slack_enabled": bool(slack_enabled) if slack_enabled is not None else False,
        "slack_webhook_url": webhook,
    }
    # Keep Slack validation ahead of any writes so mixed storage updates stay
    # effectively atomic for user-visible behavior.
    user_id = int(current_user["id"])
    user_settings = auth_service.get_user_notification_settings(user_id)
    email_field_names = {
        "email_address",
        "digest_email_enabled",
        "alert_email_enabled",
        "frequency",
    }
    email_fields_set = fields_set & email_field_names
    if email_fields_set:
        email_address = (
            payload.email_address
            if "email_address" in email_fields_set
            else user_settings["email_address"]
        )
        digest_toggle = (
            payload.digest_email_enabled
            if "digest_email_enabled" in email_fields_set
            else user_settings["digest_email_enabled"]
        )
        alert_toggle = (
            payload.alert_email_enabled
            if "alert_email_enabled" in email_fields_set
            else user_settings["alert_email_enabled"]
        )
        frequency = (
            payload.frequency
            if "frequency" in email_fields_set
            else user_settings["frequency"]
        )
        clean_email = email_address or ""
        digest_enabled = digest_toggle and bool(clean_email.strip())
        alert_enabled = alert_toggle and bool(clean_email.strip())
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address=clean_email,
            digest_email_enabled=digest_enabled,
            alert_email_enabled=alert_enabled,
            frequency=frequency,
        )
    try:
        _save_config(slack_cfg)
    except Exception:
        logger.warning(
            "Config save failed, ensuring app_config table exists and retrying",
            exc_info=True,
        )
        _safe_write(
            """
            CREATE TABLE IF NOT EXISTS app_config (
                config_key TEXT PRIMARY KEY,
                config_value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
        _save_config(slack_cfg)
    return {"ok": True}


def build_digest_data() -> dict:
    today = date.today()
    week_ago = today - timedelta(days=7)

    topics = _safe_query(
        """
        SELECT tw.topic_id AS id, t.display_name,
               COALESCE(t.category, '') AS category
        FROM topic_watchlist tw
        JOIN topic t ON t.id = tw.topic_id
        WHERE tw.is_active = TRUE AND t.status IN ('active', 'watching')
        ORDER BY t.display_name
        """
    )
    if not topics:
        return {"topics": [], "movers": [], "new_alerts": [], "date": str(today)}

    topic_ids = [t["id"] for t in topics]
    name_map = {t["id"]: t["display_name"] for t in topics}

    scores = _safe_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (topic_id)
                   topic_id, composite_score, platform_count, score_date
            FROM topic_score
            WHERE topic_id = ANY(%s)
            ORDER BY topic_id, score_date DESC
        ),
        prior AS (
            SELECT l.topic_id,
                   (SELECT ts.composite_score FROM topic_score ts
                    WHERE ts.topic_id = l.topic_id AND ts.score_date <= l.score_date - INTERVAL '7 days'
                    ORDER BY ts.score_date DESC LIMIT 1) AS score_prior
            FROM latest l
        )
        SELECT l.topic_id, l.composite_score, l.platform_count,
               p.score_prior,
               CASE WHEN p.score_prior > 0
                    THEN (l.composite_score - p.score_prior) / p.score_prior
                    ELSE NULL END AS change_pct
        FROM latest l
        LEFT JOIN prior p ON p.topic_id = l.topic_id
        """,
        [topic_ids],
    )
    score_map = {r["topic_id"]: r for r in scores}

    movers = []
    for tid, sc in score_map.items():
        pct = sc.get("change_pct")
        if pct is not None and abs(float(pct)) >= 0.15:
            direction = "up" if float(pct) > 0 else "down"
            movers.append(
                {
                    "name": name_map.get(tid, f"Topic {tid}"),
                    "topic_id": tid,
                    "score": float(sc["composite_score"])
                    if sc.get("composite_score")
                    else 0,
                    "change_pct": float(pct),
                    "direction": direction,
                    "platforms": int(sc["platform_count"])
                    if sc.get("platform_count")
                    else 0,
                }
            )
    movers.sort(key=lambda x: abs(x["change_pct"]), reverse=True)

    new_alerts = _safe_query(
        """
        SELECT source, subject_title, subject_author, improvement, detected_date
        FROM discovery_alert
        WHERE status = 'new' AND detected_date >= %s
        ORDER BY detected_date DESC, improvement DESC NULLS LAST
        LIMIT 10
        """,
        [week_ago],
    )

    return {
        "date": str(today),
        "topic_count": len(topics),
        "movers": movers[:10],
        "new_alerts": [dict(r) for r in new_alerts],
    }


def render_digest_text(data: dict) -> str:
    lines = [
        f"Audience Intelligence Digest -- {data['date']}",
        f"{data.get('topic_count', 0)} IPs tracked",
        "",
    ]

    movers = data.get("movers", [])
    if movers:
        lines.append("TOP MOVERS THIS WEEK")
        lines.append("-" * 40)
        for m in movers:
            arrow = "^" if m["direction"] == "up" else "v"
            lines.append(
                f"  {arrow} {m['name']}: score {m['score']:.0f} "
                f"({m['change_pct']:+.0%}) across {m['platforms']} platforms"
            )
        lines.append("")

    alerts = data.get("new_alerts", [])
    if alerts:
        lines.append("NEW DISCOVERIES")
        lines.append("-" * 40)
        for a in alerts:
            imp_val = a.get("improvement")
            imp = f" (+{float(imp_val) * 100:.0f}%)" if imp_val else ""
            author = f" by {a['subject_author']}" if a.get("subject_author") else ""
            lines.append(f"  [{a['source']}] {a['subject_title']}{author}{imp}")
        lines.append("")

    if not movers and not alerts:
        lines.append("No significant changes this period. All quiet.")

    return "\n".join(lines)


def _esc(s: str) -> str:
    return html.escape(str(s)) if s else ""


def render_digest_html(data: dict) -> str:
    movers_html = ""
    for m in data.get("movers", []):
        color = "#2b9a8b" if m["direction"] == "up" else "#c0392b"
        arrow = "&#9650;" if m["direction"] == "up" else "&#9660;"
        movers_html += f"""
        <tr>
            <td style="padding:8px 12px;border-bottom:1px solid #eee;">
                <strong>{_esc(m["name"])}</strong>
            </td>
            <td style="padding:8px 12px;border-bottom:1px solid #eee;text-align:center;">
                {m["score"]:.0f}
            </td>
            <td style="padding:8px 12px;border-bottom:1px solid #eee;color:{color};text-align:center;">
                <span>{arrow}</span> {m["change_pct"]:+.0%}
            </td>
            <td style="padding:8px 12px;border-bottom:1px solid #eee;text-align:center;">
                {m["platforms"]}
            </td>
        </tr>"""

    alerts_html = ""
    for a in data.get("new_alerts", []):
        imp_val = a.get("improvement")
        imp = (
            f" <span style='color:#2b9a8b;'>(+{float(imp_val) * 100:.0f}%)</span>"
            if imp_val
            else ""
        )
        author = (
            f" <span style='color:#999;'>by {_esc(a['subject_author'])}</span>"
            if a.get("subject_author")
            else ""
        )
        alerts_html += f"""
        <tr>
            <td style="padding:6px 12px;border-bottom:1px solid #eee;">
                <span style="background:#e8f5e9;padding:2px 8px;border-radius:4px;font-size:12px;">{_esc(a["source"])}</span>
            </td>
            <td style="padding:6px 12px;border-bottom:1px solid #eee;">
                {_esc(a["subject_title"])}{author}{imp}
            </td>
        </tr>"""

    return f"""
    <div style="font-family:'Helvetica Neue',Arial,sans-serif;max-width:640px;margin:0 auto;color:#1c1d1f;">
        <div style="background:linear-gradient(135deg,#1e4e5c,#2b9a8b);padding:24px 32px;border-radius:12px 12px 0 0;">
            <h1 style="margin:0;color:white;font-size:22px;">Audience Intelligence</h1>
            <p style="margin:4px 0 0;color:rgba(255,255,255,0.8);font-size:14px;">
                Daily Digest -- {data["date"]}
            </p>
        </div>
        <div style="background:white;padding:24px 32px;border:1px solid #eee;border-top:none;">
            <p style="color:#61656b;font-size:14px;margin:0 0 20px;">
                {data.get("topic_count", 0)} IPs on your watchlist
            </p>

            {'<h2 style=\'font-size:16px;margin:20px 0 12px;color:#1e4e5c;\'>Top Movers</h2><table style="width:100%;border-collapse:collapse;"><thead><tr style="font-size:12px;color:#999;text-transform:uppercase;"><th style="text-align:left;padding:8px 12px;">IP</th><th style="padding:8px 12px;">Score</th><th style="padding:8px 12px;">Change</th><th style="padding:8px 12px;">Platforms</th></tr></thead><tbody>' + movers_html + "</tbody></table>" if movers_html else "<p style='color:#999;'>No significant movers this period.</p>"}

            {"<h2 style='font-size:16px;margin:20px 0 12px;color:#1e4e5c;'>New Discoveries</h2><table style=\"width:100%;border-collapse:collapse;\"><tbody>" + alerts_html + "</tbody></table>" if alerts_html else ""}
        </div>
        <div style="padding:16px 32px;background:#f4efe9;border-radius:0 0 12px 12px;text-align:center;">
            <p style="margin:0;font-size:12px;color:#999;">Audience Intelligence -- Cross-platform attention radar</p>
        </div>
    </div>
    """


def send_email_digest(to_addr: str, subject: str, html_body: str, text: str) -> bool:
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "digest@audience-intelligence.app")

    if not smtp_host:
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = to_addr
    msg.attach(MIMEText(text, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP(smtp_host, smtp_port) as server:
        if smtp_port != 25:
            server.starttls()
        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_from, [to_addr], msg.as_string())
    return True


def send_slack_digest(webhook_url: str, text: str) -> bool:
    if not webhook_url:
        return False
    resp = requests.post(
        webhook_url,
        json={"text": text},
        timeout=10,
    )
    return resp.status_code == 200


@router.post("/api/digest/send")
def send_digest_now(request: Request, force: bool = False):
    current_user = require_current_user(request)
    try:
        cfg = _get_config()
    except Exception:
        logger.warning(
            "Failed to load digest config for send, using defaults", exc_info=True
        )
        cfg = {}

    user_settings = auth_service.get_user_notification_settings(int(current_user["id"]))
    # "Send now" is intentionally a preview-to-self action from the UI.
    # Scheduled/batch fan-out to all opted-in digest recipients is a separate path.
    frequency = user_settings.get("frequency", "daily")
    if not force and frequency == "weekly" and date.today().weekday() != 0:
        return {
            "generated": False,
            "email_sent": False,
            "slack_sent": False,
            "skipped": True,
            "reason": f"Weekly digest only sends on Mondays. Today is {date.today().strftime('%A')}. Use force=true to override.",
        }

    data = build_digest_data()
    text = render_digest_text(data)
    html = render_digest_html(data)

    results = {
        "generated": True,
        "email_sent": False,
        "slack_sent": False,
        "preview_text": text,
    }

    if user_settings["digest_email_enabled"] and user_settings["email_address"]:
        try:
            results["email_sent"] = send_email_digest(
                user_settings["email_address"],
                f"Audience Intelligence Digest -- {data['date']}",
                html,
                text,
            )
        except Exception as e:
            results["email_error"] = str(e)

    webhook = cfg.get("slack_webhook_url") or os.getenv("SLACK_WEBHOOK_URL", "")
    if cfg.get("slack_enabled") and webhook:
        try:
            results["slack_sent"] = send_slack_digest(webhook, text)
        except Exception as e:
            results["slack_error"] = str(e)

    return results


@router.get("/api/digest/preview")
def preview_digest():
    data = build_digest_data()
    return {
        "text": render_digest_text(data),
        "html": render_digest_html(data),
        "data": data,
    }
