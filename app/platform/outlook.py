"""Outlook / Microsoft Graph mailbox adapter (PROPOSED, backlog B-04, dependency DP-03).

One delegated account (for example an outlook.com mailbox, tenant "consumers"), connected by an administrator through
the OAuth 2.0 authorization-code flow with PKCE.

* Inbound (SA-FR-01, PR-FR-11): JOB-01 reads OUTLOOK_MAIL_FOLDER through a Graph delta query, fetches each message as
  MIME and hands it to the one ingest path (`mail.parse_eml` -> `mail.ingest`). Only mail received AFTER the connection
  was made is ingested: connecting a personal mailbox never pulls its history into the agents. Replies are filed in the
  mailbox (sales|purchase) of the thread they answer; new conversations go to OUTLOOK_INBOUND_MAILBOX. Nothing in the
  mailbox is changed by reading.
* Outbound: `send()` is called only by `mail.send`, which `platform/execution.py` alone calls (rule 4), and only when
  MAIL_MODE=outlook AND ALLOW_EXTERNAL_SEND=true (rule 5) and the recipient passes MAIL_ALLOWED_RECIPIENTS.

Tokens: the refresh token (and the PKCE verifier while a sign-in is pending) is stored Fernet-encrypted with a key
derived from OUTLOOK_CLIENT_SECRET; access tokens live only in process memory. Rotating the client secret therefore
requires reconnecting. The OAuth state is single use, expires after 10 minutes and only its SHA-256 is stored.
Mail content stays untrusted (rule 2): it enters through the same ingest path as the simulator.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import Forbidden, ToolError
from app.core.timeutil import aware, now
from app.models.platform import MailConnection, MailMessage, User
from app.platform import audit

PROVIDER = "outlook"
STATE_TTL = timedelta(minutes=10)
MAX_MIME_BYTES = 25 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 3 * 1024 * 1024  # Graph inline attachment limit (larger needs an upload session: not implemented)
MAX_PAGES_PER_POLL = 20
WELL_KNOWN_FOLDERS = {"inbox", "archive", "junkemail", "drafts", "sentitems", "deleteditems"}

# Tests replace this with httpx.MockTransport; production uses the default network transport.
transport: httpx.BaseTransport | None = None

_token_cache: dict[str, tuple[str, datetime]] = {}
_token_lock = threading.Lock()


# ------------------------------------------------------------------ configuration
def configured(s: Settings | None = None) -> bool:
    s = s or get_settings()
    return bool(s.outlook_enabled and s.outlook_client_id and s.outlook_client_secret.get_secret_value())


def _require_configured() -> Settings:
    s = get_settings()
    if not configured(s):
        raise ToolError("Outlook is not configured (OUTLOOK_ENABLED, OUTLOOK_CLIENT_ID, OUTLOOK_CLIENT_SECRET)",
                        code="MAIL_NOT_CONFIGURED", status=409, extra={"retryable": False})
    return s


def _authority(s: Settings) -> str:
    return (s.outlook_authority or f"https://login.microsoftonline.com/{s.outlook_tenant_id}").rstrip("/")


def _scopes(s: Settings) -> str:
    scopes = [x for x in s.outlook_scopes.replace(",", " ").split() if x]
    if "offline_access" not in scopes:
        scopes.append("offline_access")
    return " ".join(scopes)


def _fernet(s: Settings) -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"agent-backend/outlook", info=b"token-encryption").derive(
        s.outlook_client_secret.get_secret_value().encode())
    return Fernet(base64.urlsafe_b64encode(key))


def _enc(s: Settings, value: str) -> str:
    return _fernet(s).encrypt(value.encode()).decode()


def _dec(s: Settings, value: str) -> str:
    try:
        return _fernet(s).decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise ToolError("stored Outlook token cannot be read (client secret changed?); reconnect the mailbox",
                        code="MAIL_NOT_CONNECTED", status=409, extra={"retryable": False}) from exc


def _hash(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def _client() -> httpx.Client:
    return httpx.Client(transport=transport, timeout=30)


def get_connection(db: Session, *, lock: bool = False) -> MailConnection:
    q = select(MailConnection).where(MailConnection.provider == PROVIDER)
    if lock:
        q = q.with_for_update()
    conn = db.execute(q).scalar_one_or_none()
    if conn is None:
        conn = MailConnection(provider=PROVIDER, status="disconnected")
        db.add(conn)
        db.flush()
    return conn


def status(db: Session) -> dict[str, Any]:
    s = get_settings()
    conn = db.execute(select(MailConnection).where(MailConnection.provider == PROVIDER)).scalar_one_or_none()
    allowed = [a for a in (x.strip() for x in s.mail_allowed_recipients.split(",")) if a]
    return {
        "provider": PROVIDER,
        "enabled": s.outlook_enabled,
        "configured": configured(s),
        "status": conn.status if conn else "disconnected",
        "account_email": conn.account_email if conn else None,
        "expected_email": s.outlook_email or None,
        "folder": s.outlook_mail_folder,
        "inbound_mailbox": s.outlook_inbound_mailbox,
        "connected_at": conn.connected_at if conn else None,
        "last_sync_at": conn.last_sync_at if conn else None,
        "last_error": conn.last_error if conn else None,
        # Sending through Outlook needs both switches; otherwise approved sends stay in the simulator outbox.
        "send_enabled": s.mail_mode == "outlook" and s.allow_external_send,
        "allowed_recipients": allowed,
    }


# ------------------------------------------------------------------ OAuth (authorization code + PKCE)
def start_connect(db: Session, user: User) -> str:
    """Begin sign-in: store a single-use state and PKCE verifier, return Microsoft's authorize URL."""
    s = _require_configured()
    conn = get_connection(db, lock=True)
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    conn.oauth_state_hash = _hash(state)
    conn.oauth_verifier_enc = _enc(s, verifier)
    conn.oauth_user_id = user.id
    conn.oauth_expires_at = now() + STATE_TTL
    if conn.status != "connected":
        conn.status = "pending"
    audit.record(db, user.id, "mail.connection.started", "mail_connection", PROVIDER, {"provider": PROVIDER})
    params = {
        "client_id": s.outlook_client_id, "response_type": "code", "redirect_uri": s.outlook_redirect_uri,
        "response_mode": "query", "scope": _scopes(s), "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
    }
    if s.outlook_email:
        params["login_hint"] = s.outlook_email
    return f"{_authority(s)}/oauth2/v2.0/authorize?{urlencode(params, quote_via=quote)}"


def _token_request(s: Settings, data: dict[str, str]) -> dict[str, Any]:
    body = {"client_id": s.outlook_client_id, "client_secret": s.outlook_client_secret.get_secret_value(),
            "scope": _scopes(s), **data}
    try:
        with _client() as c:
            r = c.post(f"{_authority(s)}/oauth2/v2.0/token", data=body)
    except httpx.HTTPError as exc:
        raise ToolError(f"Microsoft sign-in service unreachable: {type(exc).__name__}", code="MAIL_PROVIDER_ERROR",
                        extra={"retryable": True}) from exc
    payload = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or "access_token" not in payload:
        # Only the error code is kept: error_description can echo request data.
        err = payload.get("error", f"http_{r.status_code}")
        raise ToolError(f"Microsoft sign-in refused: {err}", code="MAIL_AUTH_FAILED", status=409,
                        extra={"retryable": False, "provider_error": err})
    return payload


def complete_connect(db: Session, *, state: str, code: str) -> MailConnection:
    """OAuth callback: check the state, exchange the code, confirm the account, store the refresh token encrypted."""
    s = _require_configured()
    conn = get_connection(db, lock=True)
    ok = (conn.oauth_state_hash and hmac.compare_digest(conn.oauth_state_hash, _hash(state))
          and conn.oauth_expires_at and aware(conn.oauth_expires_at) > now())
    verifier_enc, starter = conn.oauth_verifier_enc, conn.oauth_user_id
    # Single use, whatever happens next.
    conn.oauth_state_hash = conn.oauth_verifier_enc = conn.oauth_expires_at = None
    conn.oauth_user_id = None
    if not ok or not verifier_enc:
        if conn.status == "pending":
            conn.status = "disconnected"
        raise Forbidden("sign-in link expired or not recognised; start again from Admin", code="OAUTH_STATE_INVALID")
    user = db.get(User, starter) if starter else None
    from app.core.security import has_perm

    if not user or not user.active or not has_perm(user.roles, "policies.write"):
        raise Forbidden("the user who started this sign-in may no longer connect mailboxes", code="OAUTH_STATE_INVALID")

    tok = _token_request(s, {"grant_type": "authorization_code", "code": code, "redirect_uri": s.outlook_redirect_uri,
                             "code_verifier": _dec(s, verifier_enc)})
    if "refresh_token" not in tok:
        raise ToolError("Microsoft did not return a refresh token (offline_access not granted)", code="MAIL_AUTH_FAILED",
                        status=409, extra={"retryable": False})
    me = _get_json_with_token(s, tok["access_token"], "/me?$select=mail,userPrincipalName,displayName")
    # A personal account can report its address as `mail` or only as `userPrincipalName`; either may be the one configured.
    names = {(me.get(k) or "").strip().lower() for k in ("mail", "userPrincipalName")} - {""}
    expected = s.outlook_email.strip().lower()
    email = expected if expected in names else (me.get("mail") or me.get("userPrincipalName") or "").strip().lower()
    if expected and expected not in names:
        conn.status = "error" if conn.refresh_token_enc else "disconnected"
        seen = ", ".join(sorted(names)) or "an account without an email address"
        # Shown on the admin's Mail tab so the mismatch can be fixed: it names the administrator's own sign-in only.
        conn.last_error = (f"Microsoft signed in {seen}, but OUTLOOK_EMAIL is {expected}. Sign in with that account, "
                           "or set OUTLOOK_EMAIL to the signed-in address and restart the API.")
        audit.record(db, user.id, "mail.connection.refused", "mail_connection", PROVIDER,
                     {"reason": "account mismatch", "signed_in": seen})
        raise Forbidden("signed in with a different account than OUTLOOK_EMAIL; sign in with the configured account",
                        code="OAUTH_ACCOUNT_MISMATCH")
    reconnect_same = conn.account_email == email and conn.delta_link
    conn.refresh_token_enc = _enc(s, tok["refresh_token"])
    conn.account_email = email
    conn.status = "connected"
    conn.connected_by = user.id
    conn.last_error = None
    if not reconnect_same:
        # A new account (or first connection) starts from now: earlier mail is never ingested.
        conn.connected_at, conn.delta_link, conn.folder_id = now(), None, None
    _cache_token(tok)
    audit.record(db, user.id, "mail.connection.connected", "mail_connection", PROVIDER,
                 {"account": email, "reconnect": bool(reconnect_same)})
    return conn


def disconnect(db: Session, user: User) -> MailConnection:
    conn = get_connection(db, lock=True)
    conn.refresh_token_enc = None
    conn.delta_link = conn.folder_id = None
    conn.oauth_state_hash = conn.oauth_verifier_enc = conn.oauth_expires_at = conn.oauth_user_id = None
    conn.status = "disconnected"
    conn.last_error = None
    with _token_lock:
        _token_cache.pop(PROVIDER, None)
    audit.record(db, user.id, "mail.connection.disconnected", "mail_connection", PROVIDER, {"account": conn.account_email})
    return conn


def _cache_token(tok: dict[str, Any]) -> str:
    exp = now() + timedelta(seconds=max(int(tok.get("expires_in", 3600)) - 120, 60))
    with _token_lock:
        _token_cache[PROVIDER] = (tok["access_token"], exp)
    return tok["access_token"]


def _access_token(db: Session, conn: MailConnection, *, force: bool = False) -> str:
    s = _require_configured()
    if conn.status != "connected" or not conn.refresh_token_enc:
        raise ToolError("Outlook mailbox is not connected", code="MAIL_NOT_CONNECTED", status=409, extra={"retryable": False})
    with _token_lock:
        cached = _token_cache.get(PROVIDER)
    if cached and not force and cached[1] > now():
        return cached[0]
    try:
        tok = _token_request(s, {"grant_type": "refresh_token", "refresh_token": _dec(s, conn.refresh_token_enc)})
    except ToolError as exc:
        if exc.code == "MAIL_AUTH_FAILED":
            conn.status = "error"
            conn.last_error = "Microsoft sign-in expired or was revoked; reconnect the mailbox"
            raise ToolError(conn.last_error, code="MAIL_NOT_CONNECTED", status=409, extra={"retryable": False}) from exc
        raise
    if tok.get("refresh_token"):
        conn.refresh_token_enc = _enc(s, tok["refresh_token"])  # Microsoft rotates refresh tokens
    return _cache_token(tok)


# ------------------------------------------------------------------ Graph calls
def _url(s: Settings, path: str) -> str:
    return path if path.startswith("https://") else f"{s.outlook_graph_base_url.rstrip('/')}{path}"


def _raise_for(r: httpx.Response, what: str) -> None:
    if r.status_code < 400:
        return
    try:
        err = (r.json().get("error") or {}).get("code", "")
    except ValueError:
        err = ""
    retryable = r.status_code == 429 or r.status_code >= 500
    raise ToolError(f"Outlook {what} failed: HTTP {r.status_code} {err}".strip(), code="MAIL_PROVIDER_ERROR",
                    extra={"retryable": retryable, "http_status": r.status_code})


def _get_json_with_token(s: Settings, token: str, path: str) -> dict[str, Any]:
    try:
        with _client() as c:
            r = c.get(_url(s, path), headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as exc:
        raise ToolError(f"Microsoft Graph unreachable: {type(exc).__name__}", code="MAIL_PROVIDER_ERROR",
                        extra={"retryable": True}) from exc
    _raise_for(r, "profile read")
    return r.json()


def _graph(db: Session, conn: MailConnection, method: str, path: str, *, what: str, json: Any = None,
           headers: dict[str, str] | None = None) -> httpx.Response:
    s = get_settings()
    for attempt in (0, 1):
        token = _access_token(db, conn, force=attempt == 1)
        try:
            with _client() as c:
                r = c.request(method, _url(s, path), json=json,
                              headers={"Authorization": f"Bearer {token}", **(headers or {})})
        except httpx.HTTPError as exc:
            raise ToolError(f"Microsoft Graph unreachable during {what}: {type(exc).__name__}", code="MAIL_PROVIDER_ERROR",
                            extra={"retryable": True}) from exc
        if r.status_code == 401 and attempt == 0:
            continue  # access token revoked or expired early: refresh once
        _raise_for(r, what)
        return r
    raise AssertionError("unreachable")


def _folder_id(db: Session, conn: MailConnection) -> str:
    if conn.folder_id:
        return conn.folder_id
    name = get_settings().outlook_mail_folder.strip() or "inbox"
    if name.lower() in WELL_KNOWN_FOLDERS:
        fid = _graph(db, conn, "GET", f"/me/mailFolders/{name.lower()}?$select=id", what="folder lookup").json()["id"]
    else:
        safe = name.replace("'", "''")
        found = _graph(db, conn, "GET", f"/me/mailFolders?$filter=displayName eq '{quote(safe)}'&$select=id,displayName",
                       what="folder lookup").json().get("value", [])
        if not found:
            raise ToolError(f"Outlook folder '{name}' not found (OUTLOOK_MAIL_FOLDER, top-level folders only)",
                            code="MAIL_FOLDER_NOT_FOUND", status=409, extra={"retryable": False})
        fid = found[0]["id"]
    conn.folder_id = fid
    return fid


# ------------------------------------------------------------------ inbound (JOB-01)
def _parse_dt(v: str | None) -> datetime | None:
    if not v:
        return None
    return datetime.fromisoformat(v.replace("Z", "+00:00"))


def _route_mailbox(db: Session, in_reply_to: str | None) -> str:
    if in_reply_to:
        box = db.execute(select(MailMessage.mailbox).where(MailMessage.provider_message_id == in_reply_to)).scalar_one_or_none()
        if box:
            return box
    box = get_settings().outlook_inbound_mailbox
    return box if box in {"sales", "purchase"} else "sales"


def _ingest_message(db: Session, conn: MailConnection, graph_id: str) -> bool:
    from app.platform import mail

    r = _graph(db, conn, "GET", f"/me/messages/{quote(graph_id, safe='')}/$value", what="message download")
    raw = r.content
    if len(raw) > MAX_MIME_BYTES:
        return False
    inbound = mail.parse_eml(raw, "sales")
    inbound.mailbox = _route_mailbox(db, inbound.in_reply_to)
    inbound.source = PROVIDER
    if not inbound.provider_message_id:
        inbound.provider_message_id = f"<graph-{_hash(graph_id)[:24]}@outlook.local>"
    _, created = mail.ingest(db, inbound)
    return created


def poll(db: Session) -> str:
    """JOB-01: ingest mail received since the connection was made. Safe to call concurrently (row lock)."""
    if not configured():
        return "outlook not enabled"
    conn = get_connection(db, lock=True)
    if conn.status != "connected":
        return f"outlook {conn.status}"
    since = aware(conn.connected_at) if conn.connected_at else now()
    try:
        url = conn.delta_link or (f"/me/mailFolders/{quote(_folder_id(db, conn), safe='')}/messages/delta"
                                  "?$select=id,receivedDateTime,internetMessageId")
        new = seen = pages = 0
        while url and pages < MAX_PAGES_PER_POLL:
            pages += 1
            body = _graph(db, conn, "GET", url, what="mail sync", headers={"Prefer": "odata.maxpagesize=50"}).json()
            for item in body.get("value", []):
                if "@removed" in item:
                    continue
                seen += 1
                received = _parse_dt(item.get("receivedDateTime"))
                if received and received < since:
                    continue  # history from before the connection: never ingested
                if _ingest_message(db, conn, item["id"]):
                    new += 1
            if body.get("@odata.deltaLink"):
                conn.delta_link, url = body["@odata.deltaLink"], None
            else:
                url = body.get("@odata.nextLink")
                if url:
                    conn.delta_link = url  # resume from here next time if the page cap is reached
        conn.last_sync_at = now()
        conn.last_error = None
        return f"{new} new message(s) from Outlook ({seen} checked)"
    except ToolError as exc:
        conn.last_error = exc.detail
        if exc.code == "MAIL_NOT_CONNECTED" and conn.status == "connected":
            conn.status = "error"
        raise


# ------------------------------------------------------------------ outbound (mail.send only)
def send(db: Session, out: Any) -> tuple[str, str]:
    """Send one approved message through Graph. Returns (internet message id, from address).

    Drafted first (so the Internet Message-ID is known and replies stay threaded), then sent. A failure before the
    final send leaves at most an unsent draft. A failure DURING the final send is reported as not retryable, because
    Graph cannot tell us whether the message left: a person checks Sent Items instead of risking a duplicate.
    """
    conn = get_connection(db, lock=True)
    for fn, _ct, data in out.attachments:
        if len(data) > MAX_ATTACHMENT_BYTES:
            raise ToolError(f"attachment {fn} is larger than 3 MB (Outlook upload sessions are not implemented)",
                            code="ATTACHMENT_TOO_LARGE", extra={"retryable": False})
    message = {"subject": out.subject, "body": {"contentType": "Text", "content": out.body},
               "toRecipients": [{"emailAddress": {"address": out.to}}]}
    draft_id = None
    if out.in_reply_to:
        safe = out.in_reply_to.replace("'", "''")
        found = _graph(db, conn, "GET", f"/me/messages?$filter=internetMessageId eq '{quote(safe)}'&$select=id",
                       what="original message lookup").json().get("value", [])
        if found:
            draft_id = _graph(db, conn, "POST", f"/me/messages/{quote(found[0]['id'], safe='')}/createReply",
                              what="reply draft", json={}).json()["id"]
            _graph(db, conn, "PATCH", f"/me/messages/{quote(draft_id, safe='')}", what="reply draft", json=message)
    if draft_id is None:
        draft_id = _graph(db, conn, "POST", "/me/messages", what="draft", json=message).json()["id"]
    did = quote(draft_id, safe="")
    for fn, ct, data in out.attachments:
        _graph(db, conn, "POST", f"/me/messages/{did}/attachments", what="attachment upload",
               json={"@odata.type": "#microsoft.graph.fileAttachment", "name": fn, "contentType": ct,
                     "contentBytes": base64.b64encode(data).decode()})
    pmid = _graph(db, conn, "GET", f"/me/messages/{did}?$select=internetMessageId", what="draft read").json().get(
        "internetMessageId") or f"<graph-{_hash(draft_id)[:24]}@outlook.local>"
    try:
        _graph(db, conn, "POST", f"/me/messages/{did}/send", what="send")
    except ToolError as exc:
        if exc.extra.get("http_status") in (400, 403, 404):
            raise  # refused outright: nothing left the mailbox
        raise ToolError(f"Outlook send outcome unknown ({exc.detail}); check Sent Items before retrying",
                        code="SEND_UNCERTAIN", extra={"retryable": False}) from exc
    return pmid, conn.account_email or ""

