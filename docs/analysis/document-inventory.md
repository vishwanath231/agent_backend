# Document inventory

All originals are read-only inputs. They were converted to text in a scratch area for analysis; no original was modified, renamed or moved.

| # | Document | Path | Size | Role in this build |
|---|---|---|---|---|
| 1 | AG-02 / AG-04 Complete Agent Design and Implementation (≈8,100 lines as text) | `AG-02_AG-04_Complete_Agent_Design_and_Implementation.docx` | 13.5 MB | **Primary specification.** Functional requirements SA-FR-01…31 and PR-FR-01…33, business rules SA-BR-01…10 and PR-BR-01…10, workflows WF-01/02/04 and XWF-01, approvals AP-*, tools TL-*, APIs, UI list, the Chapter 13 worked scenario, the test catalogue, assumptions AS-01…21, dependencies DP-01…16, open questions OQ-01…32 |
| 2 | README (playbook overview) | `playbook-pdf/README.pdf` | 191 KB | Program scope; "digital workforce, not a chatbot" |
| 3 | P-00 Program BRD | `playbook-pdf/00-program-brd.pdf` | 297 KB | Goals, success metrics, scope |
| 4 | P-01 Operating model | `playbook-pdf/01-operating-model.pdf` | 232 KB | Autonomy levels L1–L4, send window, human roles |
| 5 | P-02 Common agent contract | `playbook-pdf/02-common-agent-contract.pdf` | 283 KB | Result envelope, never-invent rule, confidence < 0.7 → review, request contract |
| 6 | P-03 Data model and integrations | `playbook-pdf/03-data-model-and-integrations.pdf` | 319 KB | Entities, events, adapters, data_mode live/simulated |
| 7 | P-04 Approvals governance | `playbook-pdf/04-approvals-governance.pdf` | 186 KB | Bands, matrix, ten-section package, hash binding, no self-approval, expiry |
| 8 | P-05 Management dashboard | `playbook-pdf/05-management-dashboard.pdf` | 179 KB | Dashboard feeds (D-SAL, D-PRC, D-APR, D-AGT) |
| 9 | P-06 External interaction | `playbook-pdf/06-external-interaction.pdf` | 150 KB | Mail threading, outbound rules, untrusted content |
| 10 | P-07 Cross-agent workflows | `playbook-pdf/07-cross-agent-workflows.pdf` | 208 KB | XWF-01 enquiry → shortage → procurement; event dedupe |
| 11 | P-08 Phased delivery | `playbook-pdf/08-phased-delivery.pdf` | 164 KB | Phase plan (Phase 1 = Master + Sales; this build does Sales + Procurement, see OQ-32) |
| 12 | P-09 NFR, security and traceability | `playbook-pdf/09-nfr-security-traceability.pdf` | 157 KB | Security, audit chain, RBAC, retention, open questions Q1–Q10 |
| 13 | P-10 Agent development handbook | `playbook-pdf/10-agent-development-handbook.pdf` | 214 KB | Tool design, LLM usage limits, testing expectations |
| 14 | P-11 Capability and output catalogue | `playbook-pdf/11-capability-and-output-catalog.pdf` | 267 KB | Capability names (SALES.*, PRC.*, INV.*, PRD.*, FIN.*), outputs OUT-SA/OUT-PR |
| 15–25 | Per-agent BRDs AG-00 … AG-10 | `playbook-pdf/agents/*.pdf` | — | AG-02 and AG-04 in full. AG-03, AG-05 and AG-08 only for the peer contracts that are stubbed. AG-00 for the orchestration we replace with a minimal workflow engine (OQ-23). Others are out of scope |

## How the documents were used
- **Precedence:** the implementation document wins where it is more specific than a playbook. Conflicts are listed in `conflicts-and-gaps.md`.
- The **Chapter 13 scenario** gives the acceptance numbers used by the tests: 500 pcs requested and 300 available; 168 kg billet required and 68 kg short; PR for 100 kg; quote ₹3,11,520; scores 93.81 / 63.73 / 80.00; PO ₹34,692; ETA 17-Dec.
