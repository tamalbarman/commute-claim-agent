from __future__ import annotations

import html as html_lib
import io
import os
import re
import smtplib
import ssl
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.logger import get_module_logger
from src.reporter import write_claim_reports

logger = get_module_logger("emailer")

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MAX_EMAIL_ZIP_BYTES = 20 * 1024 * 1024
try:
    IST_TZ = ZoneInfo("Asia/Kolkata")
except (ZoneInfoNotFoundError, Exception):
    IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")


def get_smtp_config() -> dict[str, str | int]:
    """Reads SMTP configuration from environment variables."""
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    raw_port = os.environ.get("SMTP_PORT", "587").strip() or "587"
    try:
        port = int(raw_port)
    except ValueError:
        port = 587
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_APP_PASSWORD", "").strip()
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
    }


def is_smtp_configured() -> bool:
    """Returns True when SMTP_USER and SMTP_APP_PASSWORD are set."""
    cfg = get_smtp_config()
    return bool(cfg["user"] and cfg["password"])


def sanitize_header_value(value: str) -> str:
    """Strips CR/LF characters to prevent email header injection."""
    return re.sub(r"[\r\n]+", " ", value).strip()


def validate_email_address(raw_email: str) -> str:
    """Validates a single email address and rejects header injection characters."""
    if not raw_email or "\r" in raw_email or "\n" in raw_email:
        raise ValueError("Invalid email address.")
    cleaned = raw_email.strip()
    if not EMAIL_RE.match(cleaned):
        raise ValueError(f"Invalid email address format: {cleaned}")
    return cleaned


def build_claim_zip_bytes(
    claims: list[dict],
    start_dt: date,
    end_dt: date,
    output_dir: Path,
    data_dir: Path,
) -> tuple[bytes, bytes, bytes, int]:
    """Builds the .xlsx, .csv, and .zip package bytes for the given claims."""
    out_folder = output_dir / f"claim_{date.today().isoformat()}"
    csv_file, xlsx_file = write_claim_reports(claims, start_dt, end_dt, out_folder)

    xlsx_bytes = xlsx_file.read_bytes()
    csv_bytes = csv_file.read_bytes()

    period_slug = f"{start_dt.isoformat()}_to_{end_dt.isoformat()}"
    zip_buf = io.BytesIO()
    included_pdfs = 0
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"Claim_{period_slug}/Reimbursement_Claim_{period_slug}.xlsx", xlsx_bytes)
        zf.writestr(f"Claim_{period_slug}/Reimbursement_Claim_{period_slug}.csv", csv_bytes)
        seen_pdf_names: set[str] = set()
        for r in claims:
            src_name = Path(r.get("source_file", "")).name
            if not src_name or src_name in seen_pdf_names:
                continue
            candidate = next(output_dir.rglob(src_name), None)
            if candidate is None and (data_dir / src_name).exists():
                candidate = data_dir / src_name
            if candidate is not None and candidate.is_file():
                zf.write(candidate, arcname=f"Claim_{period_slug}/receipts/{src_name}")
                seen_pdf_names.add(src_name)
                included_pdfs += 1

    return zip_buf.getvalue(), xlsx_bytes, csv_bytes, included_pdfs


def build_summary_email_html(
    claims: list[dict],
    start_dt: date,
    end_dt: date,
    route_label: str = "All Routes",
) -> tuple[str, str]:
    """Builds an XSS-safe HTML summary and plain-text fallback for the claim package."""
    total_amt = sum((r["amount_decimal"] for r in claims), Decimal("0.00"))
    commute_sub = sum((r["amount_decimal"] for r in claims if r["category"] == "commute"), Decimal("0.00"))
    broadband_sub = sum((r["amount_decimal"] for r in claims if r["category"] == "broadband"), Decimal("0.00"))
    gst_sub = sum(
        (
            (r["cgst_decimal"] or Decimal("0.00"))
            + (r["sgst_decimal"] or Decimal("0.00"))
            + (r["igst_decimal"] or Decimal("0.00"))
        )
        for r in claims
    )

    safe_route = html_lib.escape(route_label or "All Routes")
    safe_period = html_lib.escape(f"{start_dt.isoformat()} to {end_dt.isoformat()}")

    rows_html: list[str] = []
    plain_lines: list[str] = [
        f"Commute & Broadband Claim Summary ({route_label or 'All Routes'})",
        f"Period: {start_dt.isoformat()} to {end_dt.isoformat()}",
        f"Items: {len(claims)} | Total: INR {total_amt:,.2f} | GST Eligible: INR {gst_sub:,.2f}",
        "-" * 60,
    ]
    for r in claims:
        d_str = html_lib.escape(str(r.get("date", "-")))
        t_str = html_lib.escape(str(r.get("ride_time", "-")))
        p_str = html_lib.escape(str(r.get("provider", "-")))
        a_str = html_lib.escape(str(r.get("details_a", "-")))
        b_str = html_lib.escape(str(r.get("details_b", "-")))
        inv_str = html_lib.escape(str(r.get("invoice_id", "-")))
        amt_str = f"₹{r['amount_decimal']:,.2f}"
        rows_html.append(
            f"<tr>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{d_str}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{t_str}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{p_str}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{a_str} &rarr; {b_str}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{inv_str}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:600;'>{amt_str}</td>"
            f"</tr>"
        )
        plain_lines.append(
            f"{r.get('date', '-')} | {r.get('ride_time', '-')} | {r.get('provider', '-')} | "
            f"{r.get('details_a', '-')} -> {r.get('details_b', '-')} | {amt_str}"
        )

    html_body = f"""<!DOCTYPE html>
<html>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#1e293b;background:#f8fafc;padding:24px;">
  <div style="max-width:760px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:24px;">
    <h2 style="margin:0 0 6px 0;color:#0f172a;">Reimbursement Claim Summary</h2>
    <p style="margin:0 0 18px 0;color:#475569;font-size:14px;">
      <strong>Route / Filter:</strong> {safe_route} &nbsp;|&nbsp; <strong>Period:</strong> {safe_period}
    </p>
    <table style="width:100%;border-collapse:collapse;margin-bottom:20px;background:#f1f5f9;border-radius:8px;">
      <tr>
        <td style="padding:12px;"><strong>Total Claimable</strong><br><span style="font-size:18px;color:#2563eb;">₹{total_amt:,.2f}</span> ({len(claims)} items)</td>
        <td style="padding:12px;"><strong>Commute</strong><br>₹{commute_sub:,.2f}</td>
        <td style="padding:12px;"><strong>Broadband</strong><br>₹{broadband_sub:,.2f}</td>
        <td style="padding:12px;"><strong>GST (ITC)</strong><br>₹{gst_sub:,.2f}</td>
      </tr>
    </table>
    <table style="width:100%;border-collapse:collapse;font-size:13px;">
      <thead>
        <tr style="background:#e2e8f0;text-align:left;">
          <th style="padding:8px;">Date</th>
          <th style="padding:8px;">Time</th>
          <th style="padding:8px;">Provider</th>
          <th style="padding:8px;">Route / Account</th>
          <th style="padding:8px;">Invoice / ID</th>
          <th style="padding:8px;text-align:right;">Amount</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
    </table>
    <p style="margin:20px 0 0 0;color:#64748b;font-size:12px;">
      Attached: Claim ZIP package containing the Excel (.xlsx), CSV (.csv), and matching receipt PDFs.
    </p>
  </div>
</body>
</html>"""
    return html_body, "\n".join(plain_lines)


def send_claim_summary_email(
    recipient_email: str,
    claims: list[dict],
    start_dt: date,
    end_dt: date,
    zip_bytes: bytes,
    route_label: str = "All Routes",
) -> None:
    """Sends the HTML/text claim summary and .zip package over SMTP STARTTLS."""
    if not claims:
        raise ValueError("Cannot send an email summary with 0 claims.")
    if len(zip_bytes) > MAX_EMAIL_ZIP_BYTES:
        raise ValueError("Claim ZIP package exceeds 20 MB email attachment limit.")

    cfg = get_smtp_config()
    if not cfg["user"] or not cfg["password"]:
        raise RuntimeError("SMTP is not configured. Set SMTP_USER and SMTP_APP_PASSWORD in .env.")

    clean_recipient = validate_email_address(recipient_email)
    total_amt = sum((r["amount_decimal"] for r in claims), Decimal("0.00"))
    period_slug = f"{start_dt.isoformat()}_to_{end_dt.isoformat()}"
    safe_route = sanitize_header_value(route_label or "All Routes")

    msg = MIMEMultipart("mixed")
    msg["From"] = sanitize_header_value(str(cfg["user"]))
    msg["To"] = clean_recipient
    msg["Subject"] = sanitize_header_value(
        f"Commute Claim Summary ({safe_route} · {period_slug}) — INR {total_amt:,.2f}"
    )

    html_body, plain_body = build_summary_email_html(claims, start_dt, end_dt, route_label=route_label)
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain_body, "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt)

    zip_part = MIMEApplication(zip_bytes, _subtype="zip")
    zip_part.add_header("Content-Disposition", "attachment", filename=f"Claim_{period_slug}.zip")
    msg.attach(zip_part)

    ssl_ctx = ssl.create_default_context()
    with smtplib.SMTP(str(cfg["host"]), int(cfg["port"]), timeout=20) as server:
        server.ehlo()
        server.starttls(context=ssl_ctx)
        server.ehlo()
        server.login(str(cfg["user"]), str(cfg["password"]))
        server.sendmail(str(cfg["user"]), [clean_recipient], msg.as_string())

    logger.info("Sent claim summary email (%d items) to %s", len(claims), clean_recipient)


def is_schedule_due(schedule: dict, now_ist: datetime | None = None) -> bool:
    """Checks whether a saved schedule is due to run at the current IST date/time."""
    if not schedule.get("enabled", 1):
        return False
    now = now_ist or datetime.now(IST_TZ)
    today_iso = now.date().isoformat()
    if (schedule.get("last_sent_date") or "").strip() == today_iso:
        return False

    freq = (schedule.get("frequency") or "Monthly").strip().lower()
    if freq == "weekly" and now.weekday() != 0:  # Monday
        return False
    if freq == "monthly" and now.day != 1:
        return False

    raw_time = (schedule.get("send_time_ist") or "09:00").strip()
    try:
        hh, mm = [int(x) for x in raw_time.split(":", 1)]
    except Exception:
        hh, mm = 9, 0
    return (now.hour, now.minute) >= (hh, mm)
