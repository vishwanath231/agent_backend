# Model routing policy

Code: `app/platform/model_routing.py` (policy and validation) and skill front matter (`skills/*/SKILL.md`).
Live view: `GET /api/v1/llm/gateway` → `routing`. Gateway aliases: `../litellm-gateway/config.yaml`.

## Aliases

The app never names a Claude model. It names an alias, and the gateway maps the alias to a model id from its environment.

| Alias | Env var (gateway only) | Default model id | Used for |
|---|---|---|---|
| `fast-model` | `CLAUDE_FAST_MODEL` | `claude-haiku-5-5` | mail classification, reply intent, simple field extraction (ETA) |
| `standard-model` | `CLAUDE_STANDARD_MODEL` | `claude-sonnet-5-5` | customer RFQ/enquiry extraction, supplier quotation extraction, drafting |
| `reasoning-model` | `CLAUDE_REASONING_MODEL` | `claude-sonnet-5-5` | complex or ambiguous cases, **by escalation only**. Only Haiku 5.5 and Sonnet 5.5 are used (user decision 04-Dec-2026, Opus 5.5 removed), so escalation currently goes to the same model as `standard-model`. |

To change a model, change the env var and restart LiteLLM. No app change or redeploy is needed.

The default ids are the current Claude 5.5 family. That they exist **on your account** is not yet verified; run `verify_models.py`, as described in [litellm-setup.md](../infrastructure/litellm-setup.md).

## Never the model's job (deterministic code)

The model classifies and extracts from untrusted text into Pydantic schemas (ADR-004). Code computes and decides everything else:
- money, tax, landed cost, FX;
- quantities and unit conversions;
- supplier scores, bands and ranking;
- dates and ETA arithmetic;
- policy checks and approvals, including who approves and when;
- status transitions;
- external sends.

Every number that is extracted must be grounded in the source text (`platform/grounding.py`). No routing choice changes this.

## Per-skill policy (as loaded today)

| Skill | Agent | Purpose | Preferred | Allowed | Fallback | Escalation | Max out tokens | Max duration |
|---|---|---|---|---|---|---|---|---|
| SKL-SA-03 sales-mail-classification 1.1.0 | AG-02 | `sales.classify_mail` | fast | fast, standard | standard | — | 1024 | 60 s |
| SKL-SA-07 sales-reply-intent 1.1.0 | AG-02 | `sales.reply_intent` | fast | fast, standard | standard | — | 1024 | 60 s |
| SKL-SA-02 sales-enquiry-extraction 1.1.0 | AG-02 | `sales.extract_enquiry` | standard | standard, reasoning | — | reasoning below 0.5 confidence | 8000 | 180 s |
| SKL-PR-03 supplier-mail-classification 1.1.0 | AG-04 | `procurement.classify_mail` | fast | fast, standard | standard | — | 1024 | 60 s |
| SKL-PR-08 delay-pack 1.1.0 | AG-04 | `procurement.extract_eta` | fast | fast, standard | standard | — | 2048 | 60 s |
| SKL-PR-02 supplier-quote-extraction 1.1.0 | AG-04 | `procurement.extract_quote` | standard | standard, reasoning | — | reasoning below 0.5 confidence | 8000 | 180 s |

**PROPOSED, pending live evaluation:**
- Extraction moved from Opus (the previous `strong` tier) to Sonnet (`standard-model`), as the gateway specification asks.
- Escalation stays **off** (`LLM_ESCALATION_ENABLED=false`) until `skill_eval --yes` shows the standard model's accuracy on the eval sets and where escalation pays for itself.

## Rules (enforced by `skills check` at start-up and in CI)

1. `model_alias` must be one of the three aliases and must be in `allowed_model_aliases`.
2. **No downgrade.**
   - Every `fallback_aliases` entry and the escalation target must rank strictly above the preferred alias (fast < standard < reasoning).
   - Every fallback and escalation target must be in `allowed_model_aliases`.
3. Escalation needs `below_confidence` in (0, 1) and an output schema with a confidence field.
4. `max_output_tokens` must be 256–64000 and `max_duration_s` 5–600.
5. A skill without these fields keeps working: the legacy `model_tier: fast|strong` maps to `fast-model` / `standard-model`.

## Runtime behaviour

- **Fallback** only follows a provider overload (529) or provider error (5xx) on the **preferred** alias.
  - It happens once (no chains) and only when `LLM_FALLBACK_ENABLED=true`.
  - It never follows a 429: a different alias on the same Anthropic account shares the same limits.
- **Escalation** only follows a *valid* result whose confidence is below the threshold.
  - If the escalation call fails, the valid lower-tier result is kept.
- The gateway authorises each request separately.
  - An agent key lists the aliases it may use: the dev key has no `reasoning-model`; the admin key has no models.
  - A skill cannot route around this.
- Each attempt is a separate `agent_runs` row. It records `model_alias`, `model`, `route` (`primary`, `fallback` or `escalation`), `routed_from`, `retries`, `error_category` and `gateway_call_id`.
