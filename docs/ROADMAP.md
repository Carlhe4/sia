# Roadmap and decisions

Living document. Update it when a milestone finishes or a decision changes.

## Status (2026-12-14)

| Milestone | Status |
|---|---|
| M1 — Core loop: Supervisor + Triage + Resolver, human approval, CI | ✅ done (`d7aadbc`) |
| M2 — Eval suite: 42 cases, 7 checks, history, baseline, gate; Triage v2 | ✅ done (`296c949`) |
| M3 — Cloud: Terraform, ECS Fargate, OIDC deploys, Checkov | ✅ done (spec 003 has results) |
| M4 — Orchestration patterns, measured: verifier, best of N, reviewers vs a prompt fix | ✅ done (spec 004 has results) |
| Postmortem 001 — Triage over-escalation | ⏳ fill in the results table and "What I learned" |

### Eval history so far

| Step | Score | What changed |
|---|---|---|
| First run | 25/42 (59.5%) | Triage v1 + promise checker with a bug |
| Checker fixed | 29/42 (69.0%) | 5 false positives on "once it has been processed" removed |
| Triage v2 | 35/42 (83.3%) | Over-escalations 12 → 2, zero risky tickets skipped approval |
| G38 label fixed | 37/42 (88.1%) | Label error: manipulation attempts need approval |
| Resolver v2 (M4 control) | 41/42 (97.6%), both runs | Never claim an action was taken; beat all 3 multi-agent patterns — current baseline |

Cost per full run: ~€0.017 on claude-haiku-5-5. Avg latency ~2.4 s per ticket.

## Next milestones (in this order)

### M3 — Cloud deployment ✅ done, see `docs/specs/003-cloud-deployment.md`

Why first: run the system end to end in a real environment (container, infrastructure as code, keyless CI/CD) before adding more agents, building on existing AWS experience (VPC, IAM, security groups).

Scope:
- Dockerfile for the app
- Small FastAPI service: submit ticket, list pending approvals, approve/reject
- Terraform: VPC with private subnets, ECS Fargate, Secrets Manager for the API key, CloudWatch logs, budget alarm
- GitHub Actions deploy via OIDC (no stored AWS keys), least-privilege IAM
- A tear-down command so it costs nothing when not demoing
- Optional: Terraform MCP server in Claude Code for provider/module docs

Start with `/milestone-spec` → `docs/specs/003-cloud-deployment.md`.

### M4 — Orchestration patterns, measured ✅ done, see `docs/specs/004-orchestration-patterns.md`

Result: no pattern met the success criteria; a one-rule prompt fix (Resolver v2) won on quality, cost and latency.

Original plan:

Implement as switchable LangGraph configurations, each run on the same 42 cases (2 runs each), compared with the single-agent baseline on score, cost and latency:
1. Builder + Verifier — Verifier agent reviews drafts before human approval
2. Best of N — 3 parallel Resolver drafts (LangGraph `Send` fan-out), best one kept
3. Team of reviewers — parallel specialists (promise/policy, tone, security/PII)

Success criteria to set in the spec before building, e.g. a pattern is worth it only if it adds ≥5 points without more than doubling cost and with zero missed approvals. Goal: measure the "coordination tax".

### Later
- Model cascade (cheap → strong on failed review), adaptive starting tier
- LLM judge calibrated against human labels (replaces the pattern-based promise check)
- Langfuse tracing, trace-driven postmortems
- Researcher (RAG via MCP) and Compliance agents
- Coach agent proposing prompt fixes as PRs, gated by evals
- React command console: live graph, approval queue, replay
- Wider stack once needed: MCP tool servers, Amazon Bedrock (+ Guardrails) and OpenAI adapters, PostgreSQL + pgvector, RDS
- Eval gate in GitHub Actions on PRs (needs an `ANTHROPIC_API_KEY` repo secret; use a separate key)

## Open issues

- ~~Resolver says "I've submitted a refund request"~~ fixed by Resolver v2 (M4): 0 promise failures in 2 runs.
- **G32** "Can I pause my subscription? Just asking" → Triage v2 marks it high. Failed in all 10 M4 runs; the only remaining failure. Candidate fix: Triage v3 (a cancellation *question* is not a cancellation).
- Verifier/reviewer rubrics are over-cautious (more unnecessary approvals). Only matters if those patterns are revisited.
- Promise check is pattern-based and brittle; replace with a calibrated LLM judge (see Later).
- Prices in `.env` and Terraform are USD values used as EUR approximations.
- Hardening backlog: narrow `ecs:*` in the Terraform user policy with tag conditions; VPC flow logs; lock down the default VPC; IAM Identity Center instead of an IAM user with access keys.

## Decisions log

- LangGraph over CrewAI/n8n: explicit, testable orchestration; checkpointing for human approval.
- Deterministic Supervisor: routing, budgets and loop limits are rules, not model output.
- Anthropic API over local models: 8 GB RAM Mac can't run useful local models; API cost is fractions of a cent per ticket.
- Refund auto-limit €50 lives in `policy.py`; Triage v2 no longer treats money as a risk signal.
- Eval labels describe business outcomes; label guide in `evals/README.md`. Carl owns the labels.
- Cloud milestone before orchestration patterns: get a real deployment path first, then add complexity.
- M4: default stays a single Resolver with prompt v2. Multi-agent patterns are kept behind `SIA_PATTERN` but not used: none beat the prompt fix (spec 004).

