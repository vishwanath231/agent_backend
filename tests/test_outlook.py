"""Outlook / Graph mailbox adapter (PROPOSED B-04) against a fake Microsoft identity + Graph server (httpx.MockTransport).
No network, no real account. Covers: OAuth with PKCE and single-use state, account check, encrypted token storage,
history never ingested, reply routing, refresh-token rotation, the send opt-in + recipient allow-list, threaded replies,
an uncertain send outcome, RBAC."""
from __future__ import annotations

import base64
import hashlib
import json
from email.message import EmailMessage
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.core.errors import ToolError
from app.db import SessionLocal
from app.models.platform import MailConnection, MailMessage
from app.platform import mail, outlook

ACCOUNT = "agent.test@outlook.example"
GRAPH = "https://graph.test/v1.0"
AUTH = "https://login.test/consumers"


def _mime(pmid: str, subject: str, frm: str, body: str, in_reply_to: str | None = None) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = frm, ACCOUNT, subject, pmid
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
    m.set_content(body)
    return bytes(m)


class FakeMicrosoft:
    """Just enough of login.microsoftonline.com and graph.microsoft.com for the adapter."""

    def __init__(self):
        self.me_email = ACCOUNT
        self.challenge: str | None = None
        self.refresh_count = 0
        self.pages: list[dict] = []
        self.mime: dict[str, bytes] = {}
        self.calls: list[tuple[str, str]] = []
        self.sent: list[dict] = []
        self.drafts: dict[str, dict] = {}
        self.fail_send_with: int | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url, path = str(req.url), req.url.path
        self.calls.append((req.method, url))
        if url.startswith(AUTH):
            form = parse_qs(req.content.decode())
            assert form["client_secret"] == ["test-secret"] and "offline_access" in form["scope"][0]
            if form["grant_type"] == ["authorization_code"]:
                v = form["code_verifier"][0]
                calc = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
                assert calc == self.challenge, "PKCE verifier does not match the challenge"
                return httpx.Response(200, json={"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600})
            self.refresh_count += 1
            return httpx.Response(200, json={"access_token": f"at-r{self.refresh_count}",
                                             "refresh_token": f"rt-r{self.refresh_count}", "expires_in": 3600})
        assert url.startswith(GRAPH) and req.headers["authorization"].startswith("Bearer at-")
        if path.endswith("/me"):
            return httpx.Response(200, json={"userPrincipalName": self.me_email, "displayName": "Agent Test"})
        if path.endswith("/me/mailFolders/inbox"):
            return httpx.Response(200, json={"id": "FOLDER-INBOX"})
        if "/messages/delta" in path or "deltatoken" in url or "skiptoken" in url:
            return httpx.Response(200, json=self.pages.pop(0) if self.pages else {"value": [], "@odata.deltaLink": f"{GRAPH}/delta?deltatoken=d9"})
        if path.endswith("/$value"):
            return httpx.Response(200, content=self.mime[path.split("/")[-2]])
        if req.method == "GET" and path.endswith("/me/messages"):
            target = req.url.params["$filter"].split("'")[1]
            found = [{"id": gid} for gid, raw in self.mime.items() if f"Message-ID: {target}".encode() in raw]
            return httpx.Response(200, json={"value": found})
        if path.endswith("/createReply"):
            self.drafts["DRAFT-R"] = {"reply_to": path.split("/")[-2]}
            return httpx.Response(201, json={"id": "DRAFT-R"})
        if req.method == "POST" and path.endswith("/me/messages"):
            self.drafts["DRAFT-N"] = json.loads(req.content)
            return httpx.Response(201, json={"id": "DRAFT-N"})
        if req.method == "PATCH":
            self.drafts[path.split("/")[-1]].update(json.loads(req.content))
            return httpx.Response(200, json={})
        if path.endswith("/attachments"):
            self.drafts[path.split("/")[-2]].setdefault("attachments", []).append(json.loads(req.content)["name"])
            return httpx.Response(201, json={})
        if req.method == "GET" and "/me/messages/DRAFT-" in path:
            return httpx.Response(200, json={"internetMessageId": f"<{path.split('/')[-1].lower()}@outlook.example>"})
        if path.endswith("/send"):
            if self.fail_send_with:
                return httpx.Response(self.fail_send_with, json={"error": {"code": "ServiceUnavailable"}})
            self.sent.append(self.drafts[path.split("/")[-2]])
            return httpx.Response(202)
        raise AssertionError(f"unexpected call {req.method} {url}")


@pytest.fixture()
def ms(monkeypatch, client):
    s = get_settings()
    for k, v in {"outlook_enabled": True, "outlook_client_id": "client-1", "outlook_client_secret": SecretStr("test-secret"),
                 "outlook_authority": AUTH, "outlook_graph_base_url": GRAPH, "outlook_email": ACCOUNT,
                 "outlook_redirect_uri": "http://localhost:8000/auth/outlook/callback", "frontend_url": "http://console.test"}.items():
        monkeypatch.setattr(s, k, v)
    fake = FakeMicrosoft()
    monkeypatch.setattr(outlook, "transport", httpx.MockTransport(fake))
    outlook._token_cache.clear()
    yield fake
    outlook._token_cache.clear()


def _connect(admin, fake) -> str:
    r = admin.post("/api/v1/mail/connections/outlook/connect")
    assert r.status_code == 200, r.text
    q = parse_qs(urlparse(r.json()["authorize_url"]).query)
    fake.challenge = q["code_challenge"][0]
    cb = admin.tc.get(f"/auth/outlook/callback?code=code-1&state={q['state'][0]}", follow_redirects=False)
    assert cb.status_code == 303
    return cb.headers["location"]


def test_connect_uses_pkce_single_use_state_and_encrypts_the_token(login, ms):
    admin = login("admin@company.example")
    r = admin.post("/api/v1/mail/connections/outlook/connect")
    url = r.json()["authorize_url"]
    assert url.startswith(f"{AUTH}/oauth2/v2.0/authorize?")
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["login_hint"] == [ACCOUNT]
    assert q["redirect_uri"] == ["http://localhost:8000/auth/outlook/callback"]
    assert q["scope"][0].split() == ["User.Read", "Mail.ReadWrite", "Mail.Send", "offline_access"]
    ms.challenge = q["code_challenge"][0]
    cb = admin.tc.get(f"/auth/outlook/callback?code=code-1&state={q['state'][0]}", follow_redirects=False)
    assert cb.headers["location"] == "http://console.test/platform/admin?tab=mail&outlook=connected"

    with SessionLocal() as db:
        conn = db.get(MailConnection, "outlook")
        assert conn.status == "connected" and conn.account_email == ACCOUNT
        assert conn.refresh_token_enc and "rt-1" not in conn.refresh_token_enc  # stored encrypted
        assert conn.oauth_state_hash is None and conn.oauth_verifier_enc is None  # single use
    again = admin.tc.get(f"/auth/outlook/callback?code=code-1&state={q['state'][0]}", follow_redirects=False)
    assert again.headers["location"].endswith("outlook=expired")

    st = admin.get("/api/v1/mail/connections/outlook").json()
    assert st["status"] == "connected" and st["account_email"] == ACCOUNT and st["send_enabled"] is False
    assert "refresh_token" not in json.dumps(st)

    cancelled = admin.tc.get("/auth/outlook/callback?error=access_denied", follow_redirects=False)
    assert cancelled.headers["location"].endswith("outlook=cancelled")


def test_another_account_is_refused(login, ms):
    ms.me_email = "someone.else@outlook.example"
    assert _connect(login("admin@company.example"), ms).endswith("outlook=wrong_account")
    with SessionLocal() as db:
        conn = db.get(MailConnection, "outlook")
        assert conn.status == "disconnected" and conn.refresh_token_enc is None
        assert "someone.else@outlook.example" in conn.last_error and ACCOUNT in conn.last_error  # says which account


def test_the_account_may_report_its_address_as_mail_or_principal_name(login, ms, monkeypatch):
    monkeypatch.setattr(ms, "me_email", "alias@hotmail.example")  # userPrincipalName is another alias
    orig = ms.__call__

    def with_mail(req):
        if req.url.path.endswith("/me"):
            return httpx.Response(200, json={"mail": ACCOUNT, "userPrincipalName": "alias@hotmail.example"})
        return orig(req)

    monkeypatch.setattr(outlook, "transport", httpx.MockTransport(with_mail))
    assert _connect(login("admin@company.example"), ms).endswith("outlook=connected")
    with SessionLocal() as db:
        assert db.get(MailConnection, "outlook").account_email == ACCOUNT


def test_only_admins_connect_and_sales_cannot_read_status(login, ms):
    sales = login("sales.exec@company.example")
    assert sales.post("/api/v1/mail/connections/outlook/connect").status_code == 403
    assert sales.get("/api/v1/mail/connections/outlook").status_code == 403
    op = login("operator@company.example")
    assert op.get("/api/v1/mail/connections/outlook").status_code == 200  # policies.read
    assert op.post("/api/v1/mail/connections/outlook/connect").status_code == 403  # policies.write


def test_poll_ingests_only_new_mail_and_files_replies_with_their_thread(login, ms):
    admin = login("admin@company.example")
    _connect(admin, ms)
    # an RFQ the purchase mailbox sent earlier (simulator adapter): a supplier reply must land in "purchase"
    with SessionLocal() as db:
        rfq, _ = mail.send(db, mail.OutboundMail(mailbox="purchase", to="supplier@vendor.example", subject="RFQ-2026-0001",
                                                 body="Please quote", thread_id=None, in_reply_to=None))
        rfq_pmid = rfq.provider_message_id
        db.commit()
    ms.mime = {
        "G-OLD": _mime("<old@x>", "Old personal mail", "friend@x.example", "history"),
        "G-NEW": _mime("<enq-1@customer.example>", "Enquiry for 500 housings", "buyer@customer.example", "Need 500 pcs"),
        "G-REPLY": _mime("<q-1@vendor.example>", "Re: RFQ-2026-0001", "supplier@vendor.example", "Our quote", in_reply_to=rfq_pmid),
    }
    ms.pages = [
        {"value": [{"id": "G-OLD", "receivedDateTime": "2026-11-30T10:00:00Z"},
                   {"id": "G-NEW", "receivedDateTime": "2026-12-07T05:00:00Z"}],
         "@odata.nextLink": f"{GRAPH}/me/mailFolders/FOLDER-INBOX/messages/delta?skiptoken=p2"},
        {"value": [{"id": "G-REPLY", "receivedDateTime": "2026-12-07T05:05:00Z"}, {"id": "G-GONE", "@removed": {"reason": "deleted"}}],
         "@odata.deltaLink": f"{GRAPH}/me/mailFolders/FOLDER-INBOX/messages/delta?deltatoken=d1"},
    ]
    r = admin.post("/api/v1/mail/connections/outlook/sync")
    assert r.status_code == 200, r.text
    assert r.json()["detail"] == "2 new message(s) from Outlook (3 checked)"
    with SessionLocal() as db:
        got = {m.provider_message_id: m for m in db.query(MailMessage).filter(MailMessage.source == "outlook")}
        assert set(got) == {"<enq-1@customer.example>", "<q-1@vendor.example>"}  # history skipped
        assert got["<enq-1@customer.example>"].mailbox == "sales"
        assert got["<q-1@vendor.example>"].mailbox == "purchase"
        assert got["<q-1@vendor.example>"].thread_id == rfq.thread_id
        assert db.get(MailConnection, "outlook").delta_link.endswith("deltatoken=d1")

    # next poll resumes from the delta link; an expired access token is refreshed and the refresh token rotated
    outlook._token_cache.clear()
    with SessionLocal() as db:
        before = db.get(MailConnection, "outlook").refresh_token_enc
        assert outlook.poll(db) == "0 new message(s) from Outlook (0 checked)"
        db.commit()
        assert ms.refresh_count == 1 and db.get(MailConnection, "outlook").refresh_token_enc != before
    assert any("deltatoken=d1" in url for _, url in ms.calls)


def test_send_needs_opt_in_and_allow_list_then_threads_the_reply(login, ms, monkeypatch):
    admin = login("admin@company.example")
    _connect(admin, ms)
    ms.mime = {"G-ENQ": _mime("<enq-9@customer.example>", "Enquiry", "buyer@customer.example", "Need parts")}
    s = get_settings()
    out = mail.OutboundMail(mailbox="sales", to="buyer@customer.example", subject="Re: Enquiry", body="Quotation attached",
                            thread_id=None, in_reply_to="<enq-9@customer.example>", attachments=[("QUO.pdf", "application/pdf", b"%PDF-1")])

    monkeypatch.setattr(s, "mail_mode", "outlook")
    assert mail.outbound_mode() == "simulator"  # ALLOW_EXTERNAL_SEND is still false
    monkeypatch.setattr(s, "allow_external_send", True)
    assert mail.outbound_mode() == "outlook"
    with SessionLocal() as db, pytest.raises(ToolError) as e:
        mail.send(db, out)  # allow-list empty: no real send outside production
    assert e.value.code == "RECIPIENT_NOT_ALLOWED" and not ms.sent

    monkeypatch.setattr(s, "mail_allowed_recipients", "qa@company.example, @customer.example")
    with SessionLocal() as db:
        msg, mode = mail.send(db, out)
        db.commit()
        assert mode == "outlook" and msg.source == "outlook" and msg.from_addr == ACCOUNT
        assert msg.provider_message_id == "<draft-r@outlook.example>"
    assert ms.sent == [{"reply_to": "G-ENQ", "subject": "Re: Enquiry", "body": {"contentType": "Text", "content": "Quotation attached"},
                        "toRecipients": [{"emailAddress": {"address": "buyer@customer.example"}}], "attachments": ["QUO.pdf"]}]

    with SessionLocal() as db, pytest.raises(ToolError) as e:
        mail.send(db, mail.OutboundMail(mailbox="sales", to="someone@elsewhere.example", subject="x", body="y",
                                        thread_id=None, in_reply_to=None))
    assert e.value.code == "RECIPIENT_NOT_ALLOWED"


def test_a_failed_final_send_is_not_retried_automatically(login, ms, monkeypatch):
    _connect(login("admin@company.example"), ms)
    s = get_settings()
    for k, v in {"mail_mode": "outlook", "allow_external_send": True, "mail_allowed_recipients": "@customer.example"}.items():
        monkeypatch.setattr(s, k, v)
    ms.fail_send_with = 503
    with SessionLocal() as db, pytest.raises(ToolError) as e:
        mail.send(db, mail.OutboundMail(mailbox="sales", to="buyer@customer.example", subject="Quote", body="b",
                                        thread_id=None, in_reply_to=None))
    assert e.value.code == "SEND_UNCERTAIN" and e.value.extra["retryable"] is False


def test_job_is_a_no_op_when_outlook_is_off(client):
    from app.platform.scheduler import j_mail_poll

    assert j_mail_poll() == "outlook not enabled"
