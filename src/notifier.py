"""Multi-channel daily push notifications: Telegram, Discord, LINE Messaging API, Email (SMTP)."""

from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

import requests

from .analytics import INSTITUTION_LABELS, get_top_rankings

logger = logging.getLogger(__name__)


def load_dotenv(env_path: Path) -> None:
    """Minimal .env loader (does not overwrite existing environment variables)."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _fmt_yi(val: float) -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:,.2f} 億"


def _fmt_lots(val: float) -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{int(round(val)):,} 張"


def _fmt_streak(val: int) -> str:
    if val >= 2:
        return f" 連買{val}日"
    if val <= -2:
        return f" 連賣{abs(val)}日"
    return ""


def build_digest_text(
    day_analytics: dict[str, Any],
    top_n: int = 5,
    metric: str = "lots",
    exclude_etf: bool = False,
    dashboard_url: str = "",
) -> str:
    """Build a concise Traditional Chinese daily summary text for chat/email notifications."""
    d = day_analytics["date"]
    s1 = day_analytics["summary"]["1d"]
    all_sum = s1["ALL"]
    twse_sum = s1["TWSE"]
    tpex_sum = s1["TPEx"]

    lines: list[str] = [
        f"📊 台股三大法人買賣超日報（{d}）",
        "━━━━━━━━━━━━━━━━━━━━",
        f"【全市場】合計 {_fmt_yi(all_sum['total'])}",
        f"  外資 {_fmt_yi(all_sum['foreign'])} ｜ 投信 {_fmt_yi(all_sum['trust'])} ｜ 自營商 {_fmt_yi(all_sum['dealer'])}",
        f"  上市 {_fmt_yi(twse_sum['total'])} ｜ 上櫃 {_fmt_yi(tpex_sum['total'])}",
    ]

    for inst in ("foreign", "trust", "total"):
        rankings = get_top_rankings(
            day_analytics,
            institution=inst,
            window=1,
            metric=metric,
            market="ALL",
            exclude_etf=exclude_etf,
            limit=top_n,
        )
        label = INSTITUTION_LABELS[inst]
        lines.append("")
        lines.append(f"🔴 {label} 買超 Top {top_n}")
        for r in rankings["buy"]:
            price_str = f"{r['close']:.2f}" if r["close"] is not None else "-"
            val_str = (
                _fmt_lots(r["lots"])
                if metric == "lots"
                else f"+{r['amount_wan']/10000:.2f}億"
            )
            ratio_str = f" 佔{abs(r['ratio_pct']):.1f}%" if r.get("ratio_pct") is not None else ""
            lines.append(
                f"  {r['rank']}. {r['code']} {r['name']} ({price_str}) {val_str}{ratio_str}{_fmt_streak(r['streak'])}"
            )

        lines.append(f"🟢 {label} 賣超 Top {top_n}")
        for r in rankings["sell"]:
            price_str = f"{r['close']:.2f}" if r["close"] is not None else "-"
            val_str = (
                _fmt_lots(r["lots"])
                if metric == "lots"
                else f"{r['amount_wan']/10000:.2f}億"
            )
            ratio_str = f" 佔{abs(r['ratio_pct']):.1f}%" if r.get("ratio_pct") is not None else ""
            lines.append(
                f"  {r['rank']}. {r['code']} {r['name']} ({price_str}) {val_str}{ratio_str}{_fmt_streak(r['streak'])}"
            )

    if dashboard_url:
        lines.append("")
        lines.append(f"🔗 完整互動儀表板：{dashboard_url}")

    return "\n".join(lines)


def send_telegram(text: str, bot_token: str, chat_id: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    # Telegram message limit is 4096 chars
    for chunk in _split_text(text, 3900):
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True},
            timeout=15,
        )
        resp.raise_for_status()


def send_discord(text: str, webhook_url: str) -> None:
    # Discord webhook limit is 2000 chars
    for chunk in _split_text(text, 1900):
        resp = requests.post(webhook_url, json={"content": chunk}, timeout=15)
        resp.raise_for_status()


def send_line(text: str, channel_access_token: str, to_id: str = "") -> None:
    headers = {
        "Authorization": f"Bearer {channel_access_token}",
        "Content-Type": "application/json",
    }
    messages = [{"type": "text", "text": chunk} for chunk in _split_text(text, 4800)[:5]]
    if to_id:
        url = "https://api.line.me/v2/bot/message/push"
        payload: dict[str, Any] = {"to": to_id, "messages": messages}
    else:
        url = "https://api.line.me/v2/bot/message/broadcast"
        payload = {"messages": messages}

    resp = requests.post(url, headers=headers, json=payload, timeout=15)
    resp.raise_for_status()


def send_email(
    subject: str,
    text: str,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    email_to: str,
) -> None:
    recipients = [addr.strip() for addr in email_to.split(",") if addr.strip()]
    if not recipients:
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(text, "plain", "utf-8"))

    html_body = (
        "<div style='font-family: Microsoft JhengHei, sans-serif; white-space: pre-wrap; "
        "line-height: 1.6; font-size: 14px; color: #0f172a;'>"
        + text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        + "</div>"
    )
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.starttls()
        server.login(smtp_user, smtp_password)
        server.sendmail(smtp_user, recipients, msg.as_string())


def _split_text(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    curr: list[str] = []
    curr_len = 0
    for line in text.splitlines(keepends=True):
        if curr_len + len(line) > limit and curr:
            chunks.append("".join(curr).rstrip())
            curr = [line]
            curr_len = len(line)
        else:
            curr.append(line)
            curr_len += len(line)
    if curr:
        chunks.append("".join(curr).rstrip())
    return chunks


def dispatch_notifications(
    day_analytics: dict[str, Any],
    top_n: int = 5,
    metric: str = "lots",
    exclude_etf: bool = False,
    dry_run: bool = False,
) -> dict[str, str]:
    """Send daily digest to all configured channels. Returns status per channel."""
    dashboard_url = os.environ.get("DASHBOARD_URL", "").strip()
    text = build_digest_text(
        day_analytics,
        top_n=top_n,
        metric=metric,
        exclude_etf=exclude_etf,
        dashboard_url=dashboard_url,
    )

    if dry_run:
        print(text)
        return {"dry_run": "printed"}

    results: dict[str, str] = {}

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat:
        try:
            send_telegram(text, tg_token, tg_chat)
            results["telegram"] = "sent"
        except Exception as exc:
            logger.error("Telegram notification failed: %s", exc)
            results["telegram"] = f"error: {exc}"

    discord_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if discord_url:
        try:
            send_discord(text, discord_url)
            results["discord"] = "sent"
        except Exception as exc:
            logger.error("Discord notification failed: %s", exc)
            results["discord"] = f"error: {exc}"

    line_token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    line_to = os.environ.get("LINE_TO_ID", "").strip()
    if line_token:
        try:
            send_line(text, line_token, line_to)
            results["line"] = "sent"
        except Exception as exc:
            logger.error("LINE notification failed: %s", exc)
            results["line"] = f"error: {exc}"

    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASSWORD", "").strip()
    email_to = os.environ.get("EMAIL_TO", "").strip()
    if smtp_user and smtp_pass and email_to:
        smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
        smtp_port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
        subject = f"台股三大法人買賣超日報（{day_analytics['date']}）"
        try:
            send_email(subject, text, smtp_host, smtp_port, smtp_user, smtp_pass, email_to)
            results["email"] = "sent"
        except Exception as exc:
            logger.error("Email notification failed: %s", exc)
            results["email"] = f"error: {exc}"

    if not results:
        logger.info("No notification channels configured; skipping push.")
        results["none"] = "no channels configured"

    return results
