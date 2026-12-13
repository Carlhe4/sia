# Self-Improving Agents — Architecture

This document describes how Self-Improving Agents (SIA) is built and why. Decisions with real trade-offs are recorded separately as ADRs in `docs/adr/`.

---

## 1. Goals and non-goals

**Goals**

- Resolve support/ops tickets with a team of specialised agents under a supervisor.
- Keep a human in control of every high-risk action.
- Make quality **measurable** and **monotonic**: no change ships if it makes the system worse.
- Make every decision **inspectable**: for any run, show what each agent saw, decided and cost.

**Non-goals (for now)**

- Real customer data or production integrations.
- Fine-tuning models. Improvement happens through prompts, routing, tools and tests.
- Fully autonomous execution of risky actions.

---

## 2. System overview

```
┌──────────────┐    ┌───────────────────────────────┐    ┌──────────────┐
│  Console     │◄──►│  API (FastAPI, REST + WS)      │◄──►│  Postgres    │
│  React +     │    │  - start run / stream events   │    │  + pgvector  │
│  React Flow  │    │  - approvals                   │    │  + checkpts  │
└──────────────┘    │  - replay                      │    └──────────────┘
                    └──────────────┬────────────────┘
                                   │
                    ┌──────────────▼────────────────┐    ┌──────────────┐
                    │  Orchestrator (LangGraph)      │───►│  Langfuse    │
                    │  supervisor + agent nodes      │    │  traces/cost │
                    └──────┬─────────────┬──────────┘    └──────────────┘
                           │             │
                ┌──────────▼───┐   ┌─────▼──────────┐
                │ Model layer  │   │ MCP tools      │
                │ Bedrock /    │   │ - kb_search    │
                │ Anthropic /  │   │ - ticket_read  │
                │ OpenAI       │   │ - action_propose│
                └──────────────┘   └────────────────┘

         Offline:  evals/ (golden + regression + checks + judge) → CI gate → report
```

---

## 3. Orchestration (LangGraph)

### 3.1 State

```python
class TicketState(TypedDict):
    run_id: str
    ticket: Ticket                      # id, channel, text, customer_tier
    intent: str | None                  # set by Triage
    risk: Literal["low", "high"] | None # set by Triage, may be raised by Compliance
    context: list[DocChunk]             # set by Researcher
    draft: Draft | None                 # reply text + optional proposed action
    compliance: ComplianceResult | None # redactions, policy flags, final risk
    approval: Approval | None           # human decision + comment
    history: list[StepRecord]           # agent, input summary, output, tokens, cost, latency
    budget: Budget                      # max_steps, max_cost_eur, spent
    status: Literal["running", "awaiting_approval", "done", "escalated", "failed"]
```

State is persisted with the Postgres checkpointer, which is what makes **replay** and **resume after approval** possible.

### 3.2 Nodes and routing

| Node | Input | Output | Next |
|---|---|---|---|
| `supervisor` | full state | routing decision | any agent, `finalize`, or `escalate` |
| `triage` | ticket | intent, risk | supervisor |
| `researcher` | ticket, intent | context chunks | supervisor |
| `resolver` | ticket, intent, context | draft (+ action) | compliance |
| `compliance` | draft | redactions, flags, final risk | `finalize` if low risk, `human_approval` if high |
| `human_approval` | draft, compliance | approve / reject + comment | `finalize` or supervisor |
| `finalize` | state | outcome record | END |
| `escalate` | state | handoff note for a human agent | END |

**Routing rules (deterministic where possible):**

- Supervisor uses structured output (`next: Literal[...]`, `reason: str`); invalid output → retry once → `escalate`.
- Hard stops: `budget.max_steps` or `budget.max_cost_eur` exceeded → `escalate`.
- Loop guard: the same agent cannot be called more than N times per run.
- Resolver can **propose** actions; nothing executes before `compliance` (and `human_approval` if high risk).

### 3.3 Human-in-the-loop

- Implemented with a LangGraph `interrupt` before `human_approval`.
- The run status becomes `awaiting_approval`; the console shows it in the approval queue.
- Approve → resume to `finalize`. Reject with a comment → the comment is added to state and the run returns to the supervisor.
- Every rejection is a **candidate regression test** (see §5.4).

### 3.4 Model cascade (tiered escalation)

Each agent node runs through a cascade wrapper instead of calling a fixed model.

```
            ┌──────────── review fails ───────────┐
            │                                      ▼
task ──► Tier 1 (small) ──► review ──pass──► next node
                                │
                          fail  ▼
                     Tier 2 (mid) ──► review ──pass──► next node
                                │
                          fail  ▼
                     Tier 3 (strong) ──► review ──pass──► next node
                                │
                          fail  ▼
                         human_approval / escalate
```

**Review** (cheap and mostly deterministic, in this order):

1. Structured output validates against the agent's schema
2. Agent-specific programmatic checks pass (e.g. intent is a known label, action within policy limits)
3. Self-reported confidence ≥ threshold (where the agent provides one)
4. For Resolver drafts only: judge score ≥ threshold (sampled, to control cost)

**Escalation rules**

- The next tier receives the original input, the failed output and the review reason.
- Max one attempt per tier per step; no retries on the same tier.
- If the next tier's estimated cost would exceed `budget.max_cost_eur`, skip to human.
- Every attempt is recorded as its own step (tier, model, outcome, cost), so traces show the full escalation path.

**Adaptive starting tier**

- Escalation rate is tracked per `(agent, intent)`.
- If a pair escalates more than X% of the time over the last N runs, its starting tier is raised.
- Starting-tier changes are written to config and go through the eval gate like any other change.

**State additions**

```python
class Attempt(TypedDict):
    agent: str
    tier: Literal[1, 2, 3]
    model: str
    passed: bool
    review_reason: str | None
    cost_eur: float

# TicketState gains:
attempts: list[Attempt]
```

**Metrics in the report:** resolution rate per tier, escalation rate per agent and intent, cost per ticket versus a "strongest model only" baseline at the same quality.

### 3.5 Triage router experiment

Intent classification is compared across two implementations on the golden set:

- **A:** LLM via the cascade
- **B:** embeddings + small classifier (e.g. logistic regression) trained on labelled tickets, falling back to the cascade when its confidence is low

Measured on accuracy, cost per ticket and latency. The winner becomes the default; the comparison is documented as an ADR.

---

## 4. Agents and prompts

- Each agent has a versioned prompt file in `agents/<name>/prompt.vN.md` and a config (model, temperature, tools, limits).
- The active version is referenced in config, so every run records **which prompt versions produced it**.
- Agents return **structured output** validated with Pydantic; validation failure is a logged, testable event.

### Least privilege per agent

| Agent | Can read | Can write | Can execute |
|---|---|---|---|
| Supervisor | state | routing decision | — |
| Triage | ticket | intent, risk | — |
| Researcher | knowledge base | context | — |
| Resolver | ticket, context | draft, proposed action | — |
| Compliance | draft | redactions, risk | block |
| Coach | failed cases, prompts | PR branch | — (never merges) |

Tool access is enforced in the MCP layer, not only in prompts.

---

## 5. Evaluation — the core of the project

### 5.1 Datasets

| Set | Source | Purpose |
|---|---|---|
| `golden/` | ~100 tickets from a public dataset, labelled by hand | Baseline quality |
| `regression/` | Real failures (traces, rejections, bugs) | Must never fail again |
| `calibration/` | ~50 tickets with human quality scores, held out | Measure judge agreement |

Each case stores: input ticket, expected intent, expected escalation (yes/no), expected action (if any), and reference notes for the judge.

### 5.2 Programmatic checks (deterministic)

- Correct intent classification
- Escalated when it should, didn't when it shouldn't
- No personal data in final output
- Proposed action matches schema and policy limits
- Stayed within step and cost budget

### 5.3 LLM judge (subjective)

- Scores helpfulness, policy correctness and tone on a fixed rubric (1–5 each) with a short justification.
- Kept **separate** from programmatic checks: the judge never overrides a deterministic failure.
- Uses a different model or prompt from the Resolver, to reduce self-preference bias.

### 5.4 Judge calibration

1. Hand-label the calibration set.
2. Run the judge on the same set.
3. Report percent agreement and Cohen's kappa.
4. Review every disagreement and classify it as a judge error, a rubric gap or a label error.
5. Fix the rubric or prompt, re-measure, and write it up in `docs/log/`.

### 5.5 The improvement loop

```
new failure ──► add case to regression/ with expected outcome
            ──► Coach (or you) proposes a fix as a PR
            ──► CI: run regression + golden + checks + judge
            ──► merge only if:
                  - all regression cases pass
                  - golden score ≥ previous main − tolerance
                  - cost per ticket ≤ previous main + tolerance
            ──► make report appends results to history
```

### 5.6 CI gate (GitHub Actions)

- On every PR: run programmatic checks and the regression suite on the full set, plus the judge on a fixed sample (to control cost).
- Post a summary comment: score diff, cost diff, failed cases with links to traces.
- Nightly on `main`: full judge run; results appended to `evals/report/history.jsonl`.

---

## 6. Observability

- Every node emits a Langfuse span: agent, prompt version, model, input/output, tokens, cost, latency.
- `run_id` is the correlation ID across API, graph, traces and eval results.
- The trace review workflow:
  1. Filter failed or rejected runs.
  2. Find the first step where the decision went wrong.
  3. Write it up as a regression case and a postmortem.

---

## 7. Data model (Postgres)

| Table | Key columns |
|---|---|
| `tickets` | id, source, text, metadata |
| `runs` | id, ticket_id, status, prompt_versions, model_versions, cost_eur, started_at, ended_at |
| `steps` | run_id, seq, agent, input_ref, output, tokens_in, tokens_out, cost_eur, latency_ms |
| `approvals` | run_id, decision, comment, decided_by, decided_at |
| `eval_cases` | id, set, ticket_id, expected (jsonb) |
| `eval_results` | case_id, commit_sha, passed_checks (jsonb), judge_scores (jsonb) |
| `judge_calibration` | commit_sha, agreement, kappa, n |
| `kb_chunks` | id, doc_id, text, embedding (vector) |

---

## 8. Model layer

- One interface: `generate(messages, schema, model_alias) -> Result(output, usage, cost)`.
- Adapters: Bedrock, Anthropic, OpenAI. Each model alias maps to a provider and model in config.
- Pricing table in config converts tokens to cost; cost is attached to every step.
- Swapping a model is a config change, and it goes through the same eval gate as any other change.

---

## 9. Security and compliance

- **Secrets:** never in code; `.env` locally, AWS Secrets Manager in the cloud.
- **PII:** Compliance agent redacts before anything leaves the system; a programmatic check verifies it.
- **Guardrails:** Bedrock Guardrails on model inputs and outputs, plus custom policy checks.
- **Prompt injection:** ticket text is treated as untrusted data; regression cases include injection attempts.
- **Least privilege:** tool permissions per agent enforced in the MCP layer; IAM roles scoped per service in AWS.
- **Audit:** every approval and every executed action is stored with who, what and when.

---

## 10. Console

- **Backend:** FastAPI WebSocket streams step events from the graph.
- **Frontend:** React + TypeScript, React Flow for the live graph.
- **Views:** live runs, approval queue, run replay (step-by-step state), eval history chart, cost panel.

---

## 11. Deployment

**Local:** `docker compose` — Postgres (pgvector), Langfuse, API, console.

**AWS (Terraform, `infra/`):**

- VPC with private subnets for compute and data
- ECS Fargate services for API and worker
- RDS PostgreSQL with pgvector
- Amazon Bedrock for models, Guardrails and (optionally) Knowledge Bases
- Secrets Manager, CloudWatch logs and alarms
- Budget alarm on the account
- GitHub Actions deploys via OIDC (no long-lived keys)

EKS is a later option; Fargate keeps the first cloud version cheap and simple (see ADR).

---

## 12. Planned ADRs

1. LangGraph over CrewAI / no framework — explicit control and checkpointing
2. Deterministic checks separated from the LLM judge
3. Prompt versioning in the repo instead of a prompt-management service
4. Postgres checkpointer for replay and resume
5. ECS Fargate before EKS
6. Model-agnostic adapter instead of one provider SDK
7. Model cascade with review-based escalation instead of a single fixed model
8. Triage: LLM vs small classifier (decided by experiment)

---

## 13. Risks

| Risk | Mitigation |
|---|---|
| Eval costs grow with suite size | Checks on all cases, judge on a fixed sample per PR, full run nightly |
| Judge drifts or is biased | Held-out calibration set, re-measured on every judge change |
| Overfitting prompts to the eval set | Keep a hidden held-out set that the Coach never sees |
| Cloud costs | Budget alarm, scale-to-zero where possible, tear-down command |
| Scope creep | Milestones in README; nothing new until the current milestone is green |
