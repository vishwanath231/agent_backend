# User provisioning, password and leaver procedure

Status: implemented and tested 05-Dec-2026 (Stage 13). The procedure closes a production blocker: before this stage, a
production database had no way to get its first login, because demo seeding is refused in production
(`gcp-infra/terraform/environments/prod/terraform.tfvars` had to stay on `app_env = "demo"` for that reason).

Single sign-on is **not** implemented and no identity provider is assumed. That decision is DP-04 and belongs to the owner
(see §5).

## 1. Tool

`scripts/manage_users.py` runs with the application's own environment and role (`DATABASE_URL` = `agents_app`), in the
API container or on the API host. There is no user-administration screen, and no API endpoint changes users or roles.

| Command | Effect | Audit action |
|---|---|---|
| `list [--json]` | id, e-mail, roles, active, locked-until (never hashes) | none |
| `create --id --email --name --roles [--password-stdin]` | new active user | `user.created` |
| `set-roles --id --roles` | replaces roles; **revokes the user's sessions** | `user.roles_changed` (before/after) |
| `reset-password --id [--password-stdin]` | new password, clears the lockout, **revokes sessions** | `user.password_reset` |
| `deactivate --id --reason` | leaver: cannot sign in, **sessions revoked** at once | `user.deactivated` |
| `activate`, `unlock`, `revoke-sessions` | as named | `user.activated`, `user.unlocked`, `user.sessions_revoked` |

Every command needs `--operator "<who>"`. The audit actor is `cli:<operator>`, with actor type `system`.

- **Passwords.** A password is never a command-line argument, because it would stay in the shell history. Give it on
  stdin with `--password-stdin`, or let the tool generate one. A generated password is printed once, for hand-over
  through a secure channel, and the user replaces it under *Account → Change password*.
- **Separation of duties.** An operator or auditor role (`agent_operator`, `auditor`) combined with a business role
  that writes or decides is refused. The rule follows ADR-022 and P-04 §5. It is allowed only with
  `--allow-mixed-duties`, which the audit entry records, and needs the owner's written approval.
  `platform_admin` is outside this rule: it holds **every** permission, including every approval at every stage and on
  its own requests (ADR-025). Give it only to accountable people; its actions are audited under its own identity.
- **Roles.** Only roles in the permission matrix (`app/core/security.py`) are accepted.

## 2. Password rules and sign-in protection

- **Storage.** Argon2id hashes. Sessions are server-side, and the cookie holds a random token whose SHA-256 is stored.
- **Rules** (`password_problems`; NIST SP 800-63B §5.1.1):
  - 12 to 128 characters;
  - not a common or repetitive password;
  - must not contain the e-mail name.
- **Self-service change.** `POST /api/v1/auth/password` takes the current password and a new one that meets the rules.
  All of the user's other sessions are revoked, and the audit records `auth.password_changed` or
  `auth.password_change_failed`. The console offers it under *Account menu → Change password*.
- **Lockout.**
  - 5 failed sign-ins lock the account for 15 minutes, audited as `auth.account_locked`.
  - Sign-in is rate-limited to 5 per minute per client address. Spoofed `X-Forwarded-For` headers no longer bypass this,
    because only the console's proxy is trusted.
  - Unknown e-mail addresses take the same Argon2 time as wrong passwords, so timing does not reveal which accounts exist.
- **Sessions.**
  - Sessions last at most 12 hours in pilot and production (enforced by the configuration check).
  - Signing out revokes the session.
  - A deactivated user is refused on the next request.
- **Cookies.**
  - The session cookie is `HttpOnly` and `SameSite=Lax`, and `Secure` in pilot and production.
  - The CSRF token is double-submit and compared in constant time.

## 3. Joiner / mover / leaver

1. **Joiner.** The line manager requests the account and its roles in writing. The administrator runs `create`,
   recording the request reference in `--operator` (for example `"IT: J. Doe, REQ-123"`), and hands over the one-time
   password securely. The user changes it at first sign-in.
2. **Mover.** `set-roles` with the new roles. The user signs in again and receives the new permissions.
3. **Leaver.** `deactivate --reason "..."` on the leaving date. Then reassign the leaver's pending approvals, or delegate
   them (*Approvals → Delegation*).
4. **Monthly access review.** Compare `list --json` with the HR list. Every change is visible in the audit log
   (`user.*` actions).

## 4. Production bootstrap

Run after `python -m app.migrate` and the API start:
- `create` one `platform_admin` account (for operations);
- `create` the named business users and approvers, each with their own account;
- create no demo users (demo seeding is refused).

## 5. Decisions for the owner

| Decision | Options |
|---|---|
| Identity provider (DP-04) | keep local accounts (this procedure), or connect the company IdP (Entra ID / OIDC) later; no provider is assumed or purchased |
| Named approvers per role | needed before the pilot (pilot entry checklist) |
| Who may run `manage_users.py` | the people with shell access to the API environment |
