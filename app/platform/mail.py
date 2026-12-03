"""Mail integration (INT-MAIL). One ingest path for simulator, .eml upload and the Outlook mailbox (platform/outlook.py).

Outbound: the default 'simulator' adapter writes to the in-app outbox only. A real adapter is used only with an explicit
opt-in: MAIL_MODE=smtp (or outlook) AND ALLOW_EXTERNAL_SEND=true. A real send must also pass MAIL_ALLOWED_RECIPIENTS;
outside production an empty allow-list refuses every real send. There is never a silent fallback to another adapter.
"""
from __future__ import annotations

import email
import email.policy
import re
import secrets
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ToolError
from app.core.timeutil import now
from app.models.platform import ConversationThread, MailMessage
from app.platform import artifacts, events, policies
from app.platform.ids import next_id

_RE_PREFIX = re.compile(r"^\s*((re|fw|fwd)\s*:\s*)+", re.I)


@dataclass
class InboundAttachment:
    filename: str
    content_type: str
    content: bytes


@dataclass
class InboundMail:
    mailbox: str
    from_addr: str
    to_addrs: list[str]
    subject: str
    body_text: str
    provider_message_id: str | None = None
    in_reply_to: str | None = None
    cc_addrs: list[str] = field(default_factory=list)
    attachments: list[InboundAttachment] = field(default_factory=list)
    source: str = "simulator"


def normalise_subject(s: str) -> str:
    return _RE_PREFIX.sub("", s or "").strip()


def _find_thread(db: Session, mailbox: str, in_reply_to: str | None, subject: str, from_addr: str) -> ConversationThread | None:
    if in_reply_to:
        m = db.execute(select(MailMessage).where(MailMessage.provider_message_id == in_reply_to)).scalar_one_or_none()
        if m and m.thread_id:
            return db.get(ConversationThread, m.thread_id)
    # Fallback: same normalised subject in the same mailbox with this correspondent.
    norm = normalise_subject(subject)
    if norm:
        for t in db.execute(select(ConversationThread).where(ConversationThread.mailbox == mailbox,
                                                             ConversationThread.subject == norm)).scalars():
            for frm, tos in db.execute(select(MailMessage.from_addr, MailMessage.to_addrs).where(MailMessage.thread_id == t.id)):
                if (frm or "").lower() == from_addr or from_addr in [a.lower() for a in (tos or [])]:
                    return t
    return None


def ingest(db: Session, mail: InboundMail) -> tuple[MailMessage, bool]:
    """Store an inbound message; returns (message, created). Dedupe on provider_message_id (TC-SA-03)."""
    pmid = mail.provider_message_id or f"<sim-{secrets.token_hex(8)}@inbound.local>"
    existing = db.execute(select(MailMessage).where(MailMessage.provider_message_id == pmid)).scalar_one_or_none()
    if existing:
        return existing, False
    thread = _find_thread(db, mail.mailbox, mail.in_reply_to, mail.subject, mail.from_addr.lower())
    if thread is None:
        thread = ConversationThread(id=next_id(db, "THR"), mailbox=mail.mailbox, subject=normalise_subject(mail.subject),
                                    root_message_id=pmid)
        db.add(thread)
        db.flush()
    msg = MailMessage(
        id=next_id(db, "MSG"), provider_message_id=pmid, mailbox=mail.mailbox, direction="in", thread_id=thread.id,
        in_reply_to=mail.in_reply_to, from_addr=mail.from_addr.lower().strip(), to_addrs=[a.lower() for a in mail.to_addrs],
        cc_addrs=[a.lower() for a in mail.cc_addrs], subject=mail.subject[:500], body_text=mail.body_text or "",
        received_at=now(), source=mail.source,
    )
    db.add(msg)
    db.flush()
    att_ids = []
    for a in mail.attachments:
        art = artifacts.put(db, a.content, kind="attachment", filename=a.filename, content_type=a.content_type,
                            entity_type="mail_message", entity_id=msg.id, classification="untrusted")
        att_ids.append(art.id)
    msg.attachment_ids = att_ids
    thread.last_message_id = pmid
    events.publish(db, "mail.received", "platform", dedupe_key=pmid, entity=("mail_message", msg.id, None),
                   data={"mailbox": mail.mailbox, "message_id": msg.id, "thread_id": thread.id})
    return msg, True


def parse_eml(raw: bytes, mailbox: str) -> InboundMail:
    m = email.message_from_bytes(raw, policy=email.policy.default)
    body = m.get_body(preferencelist=("plain", "html"))
    text = body.get_content() if body else ""
    atts = [InboundAttachment(p.get_filename() or "attachment", p.get_content_type(), p.get_payload(decode=True) or b"")
            for p in m.iter_attachments()]
    return InboundMail(mailbox=mailbox, from_addr=email.utils.parseaddr(m.get("From", ""))[1],
                       to_addrs=[a for _, a in email.utils.getaddresses(m.get_all("To", []))],
                       subject=m.get("Subject", ""), body_text=text, provider_message_id=m.get("Message-ID"),
                       in_reply_to=m.get("In-Reply-To"), attachments=atts, source="eml")


# ---------------------------------------------------------------- outbound (execution service only)
@dataclass
class OutboundMail:
    mailbox: str
    to: str
    subject: str
    body: str
    thread_id: str | None
    in_reply_to: str | None
    attachments: list[tuple[str, str, bytes]] = field(default_factory=list)  # (filename, ctype, bytes)


def _send_simulator(db: Session, out: OutboundMail) -> str:
    fi = policies.get(db, "fault_injection") if get_settings().is_dev else {}
    if fi.get("mail_send_fail", 0) > 0:
        fi["mail_send_fail"] -= 1
        policies.put(db, "fault_injection", fi, "system")
        raise ToolError("simulated mail adapter failure (fault injection)", code="SEND_FAILED",
                        extra={"retryable": True})
    return f"<sim-{secrets.token_hex(10)}@outbox.local>"


def _send_smtp(out: OutboundMail) -> str:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from_sales if out.mailbox == "sales" else s.smtp_from_purchase
    msg["To"] = out.to
    msg["Subject"] = out.subject
    pmid = email.utils.make_msgid()
    msg["Message-ID"] = pmid
    if out.in_reply_to:
        msg["In-Reply-To"] = out.in_reply_to
        msg["References"] = out.in_reply_to
    msg.set_content(out.body)
    for fn, ct, data in out.attachments:
        maintype, subtype = ct.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=fn)
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        raise ToolError(f"SMTP send failed: {exc}", code="SEND_FAILED", extra={"retryable": True}) from exc
    return pmid


def outbound_mode() -> str:
    """The adapter an approved send will use: simulator unless a real adapter is explicitly opted in."""
    s = get_settings()
    if s.allow_external_send and s.mail_mode == "smtp" and s.smtp_host:
        return "smtp"
    if s.allow_external_send and s.mail_mode == "outlook" and s.outlook_enabled:
        return "outlook"
    return "simulator"


def recipient_allowed(addr: str) -> bool:
    """MAIL_ALLOWED_RECIPIENTS: exact addresses and/or "@domain" entries. Empty = nobody outside production."""
    s = get_settings()
    rules = [r.strip().lower() for r in s.mail_allowed_recipients.split(",") if r.strip()]
    a = email.utils.parseaddr(addr or "")[1].strip().lower()
    if not rules:
        return s.app_env == "production"
    return bool(a) and any(a == r or (r.startswith("@") and a.endswith(r)) for r in rules)


def send(db: Session, out: OutboundMail) -> tuple[MailMessage, str]:
    """TL-PL-04 mail.send - call ONLY from app.platform.execution."""
    s = get_settings()
    mode = outbound_mode()
    from_addr = s.smtp_from_sales if out.mailbox == "sales" else s.smtp_from_purchase
    if mode != "simulator" and not recipient_allowed(out.to):
        raise ToolError(f"real send to {out.to} refused: recipient not in MAIL_ALLOWED_RECIPIENTS", code="RECIPIENT_NOT_ALLOWED",
                        status=403, extra={"retryable": False})
    if mode == "smtp":
        pmid = _send_smtp(out)
    elif mode == "outlook":
        from app.platform import outlook

        pmid, from_addr = outlook.send(db, out)
    else:
        pmid = _send_simulator(db, out)
    thread = db.get(ConversationThread, out.thread_id) if out.thread_id else None
    if thread is None:
        thread = ConversationThread(id=next_id(db, "THR"), mailbox=out.mailbox, subject=normalise_subject(out.subject),
                                    root_message_id=pmid)
        db.add(thread)
        db.flush()
    msg = MailMessage(id=next_id(db, "MSG"), provider_message_id=pmid, mailbox=out.mailbox, direction="out",
                      thread_id=thread.id, in_reply_to=out.in_reply_to, from_addr=from_addr.lower(),
                      to_addrs=[out.to.lower()], subject=out.subject, body_text=out.body, received_at=now(),
                      source=mode, processed=True)
    db.add(msg)
    thread.last_message_id = pmid
    db.flush()
    return msg, mode
