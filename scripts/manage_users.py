"""User provisioning and leaver procedure (production readiness R-7; docs/operations/user-provisioning.md).

There is no user-administration screen: accounts are managed by an administrator with shell access to the API
environment (it uses DATABASE_URL, the runtime role). Every change is written to the audit log with the operator's name.
Passwords are never taken as command-line arguments (shell history): give one on stdin with --password-stdin, or let
the tool generate one, which it prints once for hand-over through a secure channel.

  python scripts/manage_users.py list [--json]
  python scripts/manage_users.py create --id USR-PM-02 --email a.b@company.example --name "A B" --roles purchase_manager --operator "IT: J. Doe"
  python scripts/manage_users.py set-roles --id USR-PM-02 --roles purchase_exec --operator "..."
  python scripts/manage_users.py reset-password --id USR-PM-02 --operator "..."       # revokes the user's sessions
  python scripts/manage_users.py deactivate --id USR-PM-02 --operator "..." --reason "left the company"   # leaver
  python scripts/manage_users.py activate | unlock | revoke-sessions --id USR-PM-02 --operator "..."

Separation of duties: an operator or auditor role is not combined with a business role that writes or decides
(ADR-022, P-04 §5): refused unless --allow-mixed-duties is given, and then recorded in the audit entry.
platform_admin is not part of this rule: it already holds every permission (ADR-025), so it may be given alone or with
any other role.
"""
from __future__ import annotations

import _bootstrap  # noqa: F401

import argparse
import getpass
import json
import re
import secrets
import sys

from sqlalchemy import select

from app.core.security import ADMIN_ROLE, PERMISSIONS, ROLES, hash_password, password_problems
from app.db import session_scope
from app.models.platform import User, UserSession
from app.platform import audit

OVERSIGHT_ROLES = {"agent_operator", "auditor"}
BUSINESS_AUTHORITY = (PERMISSIONS["approvals.decide"] | PERMISSIONS["sales.write"] | PERMISSIONS["procurement.write"]
                      | PERMISSIONS["policies.financial_write"] | PERMISSIONS["procurement.grn"]) - {ADMIN_ROLE}
ID_RE = re.compile(r"^USR-[A-Z0-9][A-Z0-9-]{1,26}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Refused(SystemExit):
    def __init__(self, msg: str):
        super().__init__(f"refused: {msg}")


def parse_roles(raw: str, allow_mixed: bool) -> list[str]:
    roles = sorted({r.strip() for r in raw.split(",") if r.strip()})
    unknown = [r for r in roles if r not in ROLES]
    if not roles or unknown:
        raise Refused(f"unknown or empty roles {unknown or roles}; known: {', '.join(sorted(ROLES))}")
    oversight, business = set(roles) & OVERSIGHT_ROLES, set(roles) & BUSINESS_AUTHORITY
    if oversight and business and not allow_mixed:
        raise Refused(f"{sorted(oversight)} combined with business authority {sorted(business)} breaks separation of duties "
                      "(use separate accounts, or --allow-mixed-duties with the owner's written approval)")
    return roles


def new_password(args, email: str) -> tuple[str, bool]:
    """(password, generated). Reads stdin with --password-stdin, otherwise generates one."""
    if args.password_stdin:
        pw = sys.stdin.readline().rstrip("\r\n") if not sys.stdin.isatty() else getpass.getpass("New password: ")
        problems = password_problems(pw, email)
        if problems:
            raise Refused("password rules: " + "; ".join(problems))
        return pw, False
    return secrets.token_urlsafe(18), True


def revoke_sessions(db, uid: str) -> int:
    n = 0
    for s in db.execute(select(UserSession).where(UserSession.user_id == uid, UserSession.revoked.is_(False))).scalars():
        s.revoked = True
        n += 1
    return n


def get_user(db, uid: str) -> User:
    u = db.get(User, uid)
    if u is None:
        raise Refused(f"no user {uid}")
    return u


def actor(args) -> str:
    return f"cli:{args.operator.strip()}"[:64]


def cmd_list(db, args) -> int:
    users = db.execute(select(User).order_by(User.id)).scalars().all()
    out = [{"id": u.id, "email": u.email, "name": u.name, "roles": u.roles, "active": u.active,
            "locked_until": u.locked_until.isoformat() if u.locked_until else None} for u in users]
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for r in out:
            print(f"{r['id']:16} {'active ' if r['active'] else 'INACTIVE'} {r['email']:36} {','.join(r['roles'])}"
                  + (f"  locked until {r['locked_until']}" if r["locked_until"] else ""))
    return 0


def cmd_create(db, args) -> int:
    uid, email = args.id.strip().upper(), args.email.strip().lower()
    if not ID_RE.match(uid):
        raise Refused("id must look like USR-XX-01 (USR- then letters, digits, dashes)")
    if not EMAIL_RE.match(email):
        raise Refused("not an e-mail address")
    if db.get(User, uid) or db.execute(select(User).where(User.email == email)).first():
        raise Refused("a user with this id or e-mail already exists")
    roles = parse_roles(args.roles, args.allow_mixed_duties)
    pw, generated = new_password(args, email)
    db.add(User(id=uid, email=email, name=args.name.strip(), roles=roles, password_hash=hash_password(pw), active=True,
                created_by=actor(args), updated_by=actor(args)))
    db.flush()
    audit.record(db, actor(args), "user.created", "user", uid, {"email": email, "roles": roles, "mixed_duties": args.allow_mixed_duties},
                 actor_type="system")
    print(f"created {uid} ({email}) roles={','.join(roles)}")
    if generated:
        print(f"one-time password (hand over securely; the user changes it under Account > Change password): {pw}")
    return 0


def cmd_set_roles(db, args) -> int:
    u = get_user(db, args.id)
    roles = parse_roles(args.roles, args.allow_mixed_duties)
    before = list(u.roles)
    u.roles = roles
    u.updated_by = actor(args)
    n = revoke_sessions(db, u.id)  # permissions are read per request; revoking forces a fresh sign-in with the new roles
    audit.record(db, actor(args), "user.roles_changed", "user", u.id, {"before": before, "after": roles, "sessions_revoked": n,
                                                                     "mixed_duties": args.allow_mixed_duties}, actor_type="system")
    print(f"{u.id}: roles {','.join(before)} -> {','.join(roles)}; {n} session(s) revoked")
    return 0


def cmd_reset_password(db, args) -> int:
    u = get_user(db, args.id)
    pw, generated = new_password(args, u.email)
    u.password_hash, u.failed_logins, u.locked_until, u.updated_by = hash_password(pw), 0, None, actor(args)
    n = revoke_sessions(db, u.id)
    audit.record(db, actor(args), "user.password_reset", "user", u.id, {"sessions_revoked": n}, actor_type="system")
    print(f"{u.id}: password reset; {n} session(s) revoked")
    if generated:
        print(f"one-time password (hand over securely): {pw}")
    return 0


def cmd_deactivate(db, args) -> int:
    if not (args.reason or "").strip():
        raise Refused("--reason is required")
    u = get_user(db, args.id)
    u.active, u.updated_by = False, actor(args)
    n = revoke_sessions(db, u.id)
    audit.record(db, actor(args), "user.deactivated", "user", u.id, {"reason": args.reason.strip(), "sessions_revoked": n},
                 actor_type="system")
    print(f"{u.id}: deactivated; {n} session(s) revoked. Pending approvals assigned to this user must be reassigned or delegated.")
    return 0


def cmd_activate(db, args) -> int:
    u = get_user(db, args.id)
    u.active, u.failed_logins, u.locked_until, u.updated_by = True, 0, None, actor(args)
    audit.record(db, actor(args), "user.activated", "user", u.id, {}, actor_type="system")
    print(f"{u.id}: active")
    return 0


def cmd_unlock(db, args) -> int:
    u = get_user(db, args.id)
    u.failed_logins, u.locked_until, u.updated_by = 0, None, actor(args)
    audit.record(db, actor(args), "user.unlocked", "user", u.id, {}, actor_type="system")
    print(f"{u.id}: unlocked")
    return 0


def cmd_revoke(db, args) -> int:
    u = get_user(db, args.id)
    n = revoke_sessions(db, u.id)
    audit.record(db, actor(args), "user.sessions_revoked", "user", u.id, {"sessions_revoked": n}, actor_type="system")
    print(f"{u.id}: {n} session(s) revoked")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name: str, fn, *, roles=False, pw=False, ident=True, reason=False, create=False):
        sp = sub.add_parser(name)
        sp.set_defaults(fn=fn)
        if ident:
            sp.add_argument("--id", required=True)
        sp.add_argument("--operator", required=True, help="who performs the change (recorded in the audit log)")
        if create:
            sp.add_argument("--email", required=True)
            sp.add_argument("--name", required=True)
        if roles:
            sp.add_argument("--roles", required=True, help="comma-separated")
            sp.add_argument("--allow-mixed-duties", action="store_true")
        if pw:
            sp.add_argument("--password-stdin", action="store_true", help="read the password from stdin instead of generating one")
        if reason:
            sp.add_argument("--reason", required=True)
        return sp

    lp = sub.add_parser("list")
    lp.add_argument("--json", action="store_true")
    lp.set_defaults(fn=cmd_list)
    add("create", cmd_create, roles=True, pw=True, create=True)
    add("set-roles", cmd_set_roles, roles=True)
    add("reset-password", cmd_reset_password, pw=True)
    add("deactivate", cmd_deactivate, reason=True)
    add("activate", cmd_activate)
    add("unlock", cmd_unlock)
    add("revoke-sessions", cmd_revoke)
    args = p.parse_args(argv)
    if args.cmd != "list" and not args.operator.strip():
        raise Refused("--operator must name the person making the change")
    with session_scope() as db:
        return args.fn(db, args)


if __name__ == "__main__":
    raise SystemExit(main())
