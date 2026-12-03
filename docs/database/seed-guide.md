# Seed guide

`backend/app/seed.py`, run by the scripts in `backend/scripts/`. All seeds are idempotent: a row is inserted only
when its natural key is absent. Existing rows are never overwritten and nothing is deleted. A second run inserts
0 rows; this is verified by the scripts' output and by `test_seeds_are_idempotent_and_labelled_simulated`.

| Seed | Function / script | Environments | Content |
|---|---|---|---|
| System | `seed_system` / `python scripts/seed_system.py` | all, including production | 9 policy rows (approval bands, expiry, follow-up timing, P-04 defaults) from `platform/policies.DEFAULTS` |
| Demo | `seed_demo` / `python scripts/seed_demo.py` | development, test, demo; **refused when `APP_ENV=production`** | 12 demo users (one per role), the Chapter 13 masters (4 items, stock, BOM, routings, price list, USD rate, 3 customers + contacts, 3 suppliers + supplier items, 135 purchase-history rows, 4 quality incidents) and ID floors so new IDs continue the scenario (ENQ-2026-000418, QUO-2026-0142, PR-2026-0087 ...) |
| Test | `tests/conftest.py::reset_database` | pytest on the `_test` database | TRUNCATE all application tables, then system + demo seed, before each test that needs a clean scenario |

Natural keys used for idempotency: users and items by id; stock by (item, plant); BOM by (parent, component);
routing by item; price by (item, customer, valid_from); FX by (currency, date); customers, suppliers and incidents
by id; contacts by e-mail; supplier items by (supplier, item); purchase history by (po_ref, item).

## Demo data is not business data

- Every demo master row is `source_system='fixture'`, `data_mode='simulated'`, and the UI shows a "Simulated"
  badge. Nothing in it is a real customer, supplier, price or person. Names use the reserved `.example` domain.
- Demo passwords are never in code: `DEMO_PASSWORD` from the environment, or a random value written once to
  `DATA_DIR/demo-credentials.txt` (git-ignored).
- `SEED_DEMO_DATA` defaults to `false`. Settings refuse `SEED_DEMO_DATA=true` together with `APP_ENV=production`,
  and `seed_demo` itself raises in production.
- At start-up the app runs `seed_system` always and `seed_demo` only when `SEED_DEMO_DATA=true`.

## Run

```bash
cd backend
python scripts/seed_system.py     # seed_system: 9 row(s) inserted (new)  -> second run: 0 row(s) (already present)
python scripts/seed_demo.py       # seed_demo: 178 row(s) inserted (new)  -> second run: 0 row(s)
python scripts/verify_database.py
```
