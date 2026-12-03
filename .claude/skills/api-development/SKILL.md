---
name: api-development
description: Add or change a REST endpoint under /api/v1 (backend/app/api) with RBAC, CSRF, If-Match concurrency, idempotency keys and problem+json errors, plus the matching React page. Use for any new route or UI screen in this repo.
---
# API development

Patterns
- Routers in `backend/app/api/{sales,procurement,approvals,platform,skills,auth}.py`; register new routers in `app/main.py`.
- Auth: `user = Depends(require("perm"))`; permissions live in `app/core/security.PERMISSIONS`. Row-level checks (owner, cost masking for sales_exec) in the view function.
- Mutations: CSRF header is enforced by middleware; edits need `If-Match: row_version` (`check_if_match`, 428/412); create endpoints that start work use `idempotent(request, ...)` and return 202 with a task id.
- Errors: raise `NotFound/Forbidden/Invalid/Conflict(code=...)`; never return 200 with an error body.
- Agent work is enqueued (`runtime.enqueue`), not run in the request. A request session must commit before code that opens its own session (row locks would otherwise wait on the request transaction).
- Audit every state change (`audit.record`).

Frontend
- Page in `frontend/src/pages/*.tsx`, route + permission-filtered nav item in `App.tsx`; use `useApi`, `useAction`, `DataTable`, `SearchSelect` (controlled height), `Sim` badge for simulated data. No button without a working handler.
- `cd frontend && npm run build` must pass (typecheck + bundle).

Tests: through `TestClient` in `tests/` (login helper `login(email)`), including a 403 for a wrong role.
