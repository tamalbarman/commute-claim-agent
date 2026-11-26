import email
import hashlib
import imaplib
import re
from datetime import datetime, timedelta
from email.header import decode_header
from pathlib import Path

COMMUTE_KEYWORDS = (
    "ola",
    "uber",
    "rapido",
    "yatri sathi",
    "yatrisathi",
    "wbtidcl",
    "indrive",
    "indriver",
    "snap-e",
    "snape",
    "ecoride",
    "infu",
    "blusmart",
    "meru",
    "traker",
    "trekker",
    "megacabs",
    "mega cabs",
    "quick ride",
    "savaari",
    "shuttl",
    "shuttle",
    "ride",
    "trip",
    "cab",
    "taxi",
    "invoice",
    "receipt",
)


def sanitize_filename(name: str) -> str:
    decoded, charset = decode_header(name)[0]
    if isinstance(decoded, bytes):
        name = decoded.decode(charset or "utf-8", errors="replace")
    # Normalize Windows backslashes to forward slashes across all platforms
    name = name.replace("\\", "/")
    # Extract basename to defeat all directory traversal attempts
    name = Path(name).name
    # Strip null bytes and dangerous filesystem characters
    name = name.replace("\0", "")
    name = re.sub(r'[\x00-\x1f\\/*?:"<>|]', "_", name).strip()
    return name or "invoice.pdf"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def test_imap_connection(imap_host: str, user_email: str, app_password: str) -> tuple[bool, str]:
    """Tests the IMAP connection and authentication.
    Returns (True, 'Success message') or (False, 'Detailed explanation of failure')."""
    if not user_email or not app_password:
        return False, "Missing IMAP_USER or IMAP_APP_PASSWORD in configuration."
    try:
        mail = imaplib.IMAP4_SSL(imap_host, timeout=10)
        mail.login(user_email, app_password)
        mail.select("INBOX", readonly=True)
        mail.logout()
        return True, f"Successfully authenticated with {imap_host} as {user_email}!"
    except imaplib.IMAP4.error as err:
        err_str = str(err)
        return False, (
            f"Authentication failed ({err_str}). If your account has Two-Factor Authentication (2FA) enabled, "
            "you CANNOT use your personal account password. You MUST generate a 16-character App Password at: "
            "https://myaccount.google.com/apppasswords"
        )
    except Exception as exc:
        return False, f"Connection to {imap_host} failed: {exc}"


def fetch_commute_pdfs(
    imap_host: str,
    user_email: str,
    app_password: str,
    start_date: datetime,
    end_date: datetime,
    out_dir: Path,
) -> list[Path]:
    """Download unique commute PDF receipts within [start_date, end_date] inclusive."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved_pdfs: list[Path] = []
    seen_hashes: set[str] = set()

    imap_since = start_date.strftime("%d-%b-%Y")
    # IMAP BEFORE is exclusive, so add 1 day to include end_date
    imap_before = (end_date + timedelta(days=1)).strftime("%d-%b-%Y")

    mail = imaplib.IMAP4_SSL(imap_host)
    try:
        try:
            mail.login(user_email, app_password)
        except imaplib.IMAP4.error as err:
            raise PermissionError(
                f"IMAP Authentication Failed ({err}). If 2-Factor Authentication (2FA) is active, "
                "you must use a 16-character Google App Password (generate at: https://myaccount.google.com/apppasswords) "
                "instead of your personal password."
            ) from err
        mail.select("INBOX")

        status, messages = mail.search(None, f'(SINCE "{imap_since}" BEFORE "{imap_before}")')
        if status != "OK" or not messages[0]:
            return []

        for msg_num in messages[0].split():
            _, msg_data = mail.fetch(msg_num, "(RFC822)")
            if not msg_data or not msg_data[0]:
                continue

            raw_msg = email.message_from_bytes(msg_data[0][1])
            subject = sanitize_filename(raw_msg.get("Subject", "")).lower()
            sender = (raw_msg.get("From") or "").lower()
            body_text = ""

            for part in raw_msg.walk():
                content_type = part.get_content_type()
                disposition = str(part.get("Content-Disposition", ""))

                if content_type == "text/plain" and "attachment" not in disposition:
                    payload = part.get_payload(decode=True)
                    if payload:
                        body_text += payload.decode("utf-8", errors="ignore").lower()

                if "attachment" in disposition or content_type == "application/pdf":
                    filename = part.get_filename() or ""
                    if filename.lower().endswith(".pdf") or content_type == "application/pdf":
                        context = f"{sender} {subject} {body_text} {filename.lower()}"
                        if any(k in context for k in COMMUTE_KEYWORDS):
                            pdf_bytes = part.get_payload(decode=True)
                            if not pdf_bytes:
                                continue
                            if len(pdf_bytes) > 15 * 1024 * 1024:
                                logger.warning("Skipping IMAP attachment %s: exceeds 15MB safety limit.", filename)
                                continue

                            safe_name = sanitize_filename(filename or f"invoice_{msg_num.decode()}.pdf")
                            target = out_dir / f"{msg_num.decode()}_{safe_name}"
                            target.write_bytes(pdf_bytes)

                            file_hash = sha256_file(target)
                            if file_hash in seen_hashes:
                                target.unlink()
                                continue

                            seen_hashes.add(file_hash)
                            saved_pdfs.append(target)
    finally:
        try:
            mail.logout()
        except Exception:
            pass

    return saved_pdfs