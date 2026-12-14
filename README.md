# Self-Improving Agents

**A self-improving multi-agent system where quality only goes up.**

Self-Improving Agents (SIA) is a LangGraph-orchestrated team of AI agents that resolves customer-support and operations tickets. Every failure it makes is turned into a permanent regression test, every change is gated by an evaluation suite in CI, and an LLM judge is calibrated against human labels — so the system measurably gets better, commit by commit, and can prove it.

> Quality can move forward, never back.

---

## Results

All numbers come from real eval runs (`uv run sia-eval`, 42 labelled cases, Claude Haiku), recorded in [`evals/report/history.jsonl`](evals/report/history.jsonl).

| Metric | Baseline (Triage v1) | Current (Triage v2 + Resolver v2) |
|---|---|---|
| Cases passed | 29/42 (69.0%) | **41/42 (97.6%)**, same in 2 runs |
| Correct "needs human approval" decisions | 71.4% | **97.6%** |
| Help requests sent to a human unnecessarily | 12 | **1** |
| Risky tickets that skipped approval | 0 | **0** |
| Replies claiming an action happened before approval | 3.5 per run (Resolver v1) | **0** |
| Regression cases (real failures found in traces) | 1/2 | **2/2** |
| Cost per full eval run (42 tickets) | €0.0159 | €0.0173 |
| Average latency per ticket | 2.5 s | 2.6 s |
| LLM judge agreement with human labels | not built yet | |

How it got there: a checker bug fixed (5 false positives), a prompt rewrite (Triage v2: questions are not risks; money limits live in code), and one label corrected after the model turned out to be right. Details in [`docs/log/001-triage-over-escalation.md`](docs/log/001-triage-over-escalation.md).

### Do more agents help? Measured.

Three multi-agent patterns were built as switchable LangGraph configurations and compared with a one-rule prompt fix on the same 42 cases, 2 runs each ([spec 004](docs/specs/004-orchestration-patterns.md)):

| Configuration | Pass rate | Model calls/ticket | Cost vs control | Latency |
|---|---|---|---|---|
| **Single agent, Resolver v2 (prompt fix)** | **97.6%** | 2.0 | 1.0× | 2.6 s |
| Best of 3 drafts (`Send` fan-out + selector) | 94.0% | 5.0 | 2.6× | 3.9 s |
| Builder + verifier | 88.1% | 3.8 | 1.9× | 4.8 s |
| 3 parallel specialist reviewers | 88.1% | 6.7 | 2.8× | 4.8 s |

None met the success criteria set before building, so the default stays a single agent. Most failures came from one repeated phrase; fixing the cause beat adding reviewers. Try any pattern with `SIA_PATTERN=verifier|best_of_n|reviewers uv run sia-eval`.

---

## Why this exists

Agents are easy to demo and hard to trust. The hard part of agent engineering is not getting a good answer once — it's knowing **whether a change made the system better or worse**, finding **where a decision went wrong**, and keeping **a human in control of risky actions**.

SIA is built around those three problems:

1. **Evaluation decides what ships.** No prompt, model or graph change merges without passing the eval gate.
2. **Every failure becomes a test.** Bugs found in traces or by humans are added to the suite, so they can never silently return.
3. **The judge is measured too.** The LLM judge is calibrated against human-labelled cases, and its agreement rate is published.

---

## How it works

```mermaid
flowchart LR
    T[Incoming ticket] --> S{Supervisor}
    S --> TR[Triage agent]
    TR --> S
    S --> R[Researcher agent<br/>RAG over docs]
    R --> S
    S --> RS[Resolver agent<br/>drafts reply / action]
    RS --> C[Compliance agent<br/>PII + policy check]
    C -->|low risk| D[Send / execute]
    C -->|high risk| H[[Human approval]]
    H -->|approve| D
    H -->|reject + comment| S
    D --> L[(Trace + outcome log)]
    L --> E[Eval suite & judge]
    E --> CO[Coach agent<br/>proposes prompt fixes]
    CO -->|PR, gated by evals| S
```

### The graph today

Generated from the code with `uv run sia-graph`. Solid arrows always happen; dotted arrows are the Supervisor's routing decisions.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	supervisor(supervisor)
	triage(triage)
	resolver(resolver)
	human_approval(human_approval)
	finalize(finalize)
	escalate(escalate)
	__end__([<p>__end__</p>]):::last
	__start__ --> supervisor;
	human_approval --> supervisor;
	resolver --> supervisor;
	supervisor -.-> escalate;
	supervisor -.-> finalize;
	supervisor -.-> human_approval;
	supervisor -.-> resolver;
	supervisor -.-> triage;
	triage --> supervisor;
	escalate --> __end__;
	finalize --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

The first diagram shows the target design; this one is what runs today.

### The agents

| Agent | Job | Tools / permissions |
|---|---|---|
| **Supervisor** | Routes work, decides next step, stops loops | No external tools; step and cost budget |
| **Triage** | Classifies intent, urgency and risk level | Read-only ticket data |
| **Researcher** | Finds relevant policy and help-center content | Vector search (read-only) via MCP |
| **Resolver** | Drafts the reply or proposes an action (refund, account change) | Proposes actions only — cannot execute |
| **Compliance** | Redacts personal data, checks policy, assigns risk | Read-only; can block |
| **Coach** | Reads failed cases and proposes prompt changes as PRs | Repo write via PR only; never merges |

**You** are the final authority: high-risk actions and every Coach change require human approval.

### Model cascade: cheap first, escalate on failure

Every agent step starts on the cheapest model that can plausibly do it. If the output fails review, the same task is automatically retried on a stronger model — and only if that fails too does it reach a human.

```
Tier 1  small, cheap model  ──fails review──►  Tier 2  mid model  ──fails──►  Tier 3  strongest model  ──fails──►  Human
```

- **Review triggers:** schema validation fails, a programmatic check fails, judge score below threshold, or the model reports low confidence.
- **Context carries forward:** the stronger model gets the original task plus the failed attempt and the reviewer's reason.
- **Budget-aware:** each run has a cost cap; if escalating would exceed it, the task goes straight to a human.
- **Adaptive starting tier:** if a task type keeps escalating, the router learns to start it higher — so cheap models handle what they're good at and nothing else.
- **Measured:** the eval report shows how many tasks each tier resolved, escalation rate, and cost saved versus "always use the strongest model" at equal quality.

---

## The improvement loop

```
failure found (trace review / human reject / eval fail)
      → added to regression suite with expected outcome
      → Coach proposes a fix (prompt / routing / tool change)
      → CI runs full eval suite
      → merges only if no regression and target case passes
      → report updated (quality ↑, cost ↓ — or it doesn't ship)
```

### Evaluation

- **Golden set:** human-labelled tickets with expected intent, resolution and escalation decision.
- **Programmatic checks** (deterministic): correct routing, required escalation, no PII in output, valid action schema, step and cost limits.
- **LLM judge** (subjective quality): helpfulness, correctness against policy, tone — kept separate from programmatic checks.
- **Judge calibration:** agreement with human labels (percent agreement and Cohen's kappa) is measured on a held-out set; disagreements are reviewed and documented.
- **CI gate:** a PR fails if any regression test breaks or the overall score drops beyond the threshold.

### Engineering log

Real postmortems from building the system live in [`docs/log/`](docs/log/) — what failed, how it was found in traces, what was changed and what the evals showed.

---

## Command console

A visual console for the human in the loop:

- **Live graph** — see which agent is working on which ticket, in real time
- **Approval queue** — approve, reject or comment on high-risk actions
- **Replay** — step through any past run and inspect exactly what each agent saw and decided
- **Cost and quality panel** — tokens, cost and eval score per agent and per run

---

## Tech stack

| Layer | Choice |
|---|---|
| Orchestration | Python, LangGraph |
| Tools | MCP servers |
| Models | Model-agnostic adapter: Amazon Bedrock, Anthropic, OpenAI |
| Safety | Bedrock Guardrails + custom policy checks |
| State & data | PostgreSQL + pgvector, LangGraph checkpointer |
| Observability | Langfuse (traces, cost, latency) |
| API | FastAPI (REST + WebSocket) |
| Console | React, TypeScript, React Flow |
| Infra | Terraform, Docker, AWS (ECS Fargate ARM64, ECR, SSM, CloudWatch); RDS and Bedrock planned |
| CI/CD | GitHub Actions: lint, types, tests, Checkov; OIDC deploy to ECS |

---

## Repository structure

```
sia/
├── agents/            # Agent definitions and prompts (versioned)
├── graph/             # LangGraph state, nodes, edges, routing
├── tools/             # MCP servers and tool adapters
├── models/            # Provider-agnostic model layer
├── evals/
│   ├── golden/        # Human-labelled cases
│   ├── regression/    # Cases added from real failures
│   ├── checks/        # Programmatic checks
│   ├── judge/         # LLM judge + calibration
│   └── report/        # Quality / cost over time
├── api/               # FastAPI backend
├── console/           # React command console
├── infra/             # Terraform (AWS)
├── docs/
│   ├── ARCHITECTURE.md
│   ├── adr/           # Architecture decision records
│   └── log/           # Engineering postmortems
└── .github/workflows/ # CI with eval gate
```

---

## Quickstart

```bash
git clone https://github.com/Carlhe4/sia && cd sia
uv sync
uv run pytest -q                                   # unit tests, no API key needed
uv run sia examples/refund_request.json --fake     # offline demo with canned answers

cp .env.example .env                               # add your ANTHROPIC_API_KEY
uv run sia examples/refund_request.json            # one ticket, real model, you approve
uv run sia-eval                                    # score the agents on all eval cases
```

See [`evals/README.md`](evals/README.md) for the eval suite and labelling guide.

---

## Running in AWS

SIA runs as a container on AWS Fargate in Stockholm (`eu-north-1`), deployed by GitHub Actions on every push to `main`. All infrastructure is Terraform in [`infra/`](infra/); the design and its trade-offs are in [spec 003](docs/specs/003-cloud-deployment.md).

```mermaid
flowchart LR
    Push[git push main] --> GHA[GitHub Actions<br/>tests, then deploy]
    GHA -- OIDC, no stored keys --> ECR[(ECR)]
    GHA --> ECS[ECS service]
    subgraph AWS["AWS eu-north-1"]
      ECS --> Task[Fargate task ARM64<br/>FastAPI + LangGraph]
      SSM[(SSM SecureString)] -. secrets at start .-> Task
      Task --> Logs[(CloudWatch Logs)]
    end
    You[One allowed IP<br/>+ API key] --> Task
    Task --> Model[Model API]
```

**Security properties**

- **No long-lived AWS keys in CI.** GitHub exchanges a per-run OIDC token for a role that only `main` of this repository can assume (matched on immutable owner and repo IDs).
- **Least privilege everywhere.** The task execution role can pull one image repo, write one log group and read two parameters; the running app has no AWS permissions at all. The deploy role can push one repo, update one service and pass only the two task roles to ECS.
- **Secrets never touch Terraform.** API keys live in SSM Parameter Store and are injected at container start.
- **Inbound locked down.** One CIDR on one port, plus an API key on every endpoint except `/health`. Non-root, read-only container filesystem.
- **Scanned in CI.** Checkov on Terraform and the Dockerfile: 117 checks pass; 10 are skipped inline, each with a written reason (mostly cost-versus-risk trade-offs of a demo deployment).

**Cost** (list prices, USD)

| State | Cost |
|---|---|
| Stopped (default) | Under $1/month: ECR storage, state bucket |
| Running (1 task, 0.25 vCPU ARM, public IP) | About $0.015/hour |
| Per ticket (2 model calls, Claude Haiku) | About $0.0004 |
| Budget alarm | $5/month, email at 50%, 100% and forecast 100% |

The production alternative (private subnets, NAT or VPC endpoints, load balancer with TLS) costs about $50/month before any traffic, so it is documented in the spec rather than built.

**Operating it**

```bash
scripts/cloud.sh up       # start one task, print its URL
scripts/cloud.sh status   # desired / running / task definition revision
scripts/cloud.sh logs     # follow logs
scripts/cloud.sh down     # stop: no compute or public IP charges
```

---

## Roadmap

- [x] **M1 — Core loop:** Supervisor + Triage + Resolver in LangGraph, one ticket end to end, human approval interrupt
- [x] **M2 — Evals:** 40 labelled golden cases + regression set, 7 deterministic checks, history, baseline gate
- [ ] **M3 — Observability:** Langfuse tracing, cost per agent, first trace-driven postmortem
- [x] **M4 — Orchestration patterns, measured:** verifier, best of N (`Send` fan-out), parallel reviewers vs a prompt fix (see spec 004)
- [ ] **Judge calibration:** LLM judge, agreement vs human labels, documented fixes
- [ ] **M4.5 — Model cascade:** tiered models with automatic escalation on failed review, adaptive starting tier, cost-vs-quality report
- [ ] **M4.6 — Triage router experiment:** LLM vs small embedding classifier for intent, compared on accuracy, cost and latency
- [ ] **M5 — Researcher + Compliance:** RAG over docs via MCP, PII redaction, Bedrock Guardrails
- [ ] **M6 — Coach + improvement loop:** failures → regression tests, Coach PRs, quality-over-commits report
- [ ] **M7 — Command console:** live graph, approval queue, replay
- [x] **M3 (cloud) — done early:** Terraform on AWS, OIDC deploys from GitHub, Checkov in CI (see spec 003)

---

## Data

Uses a public customer-support dataset (e.g. from Hugging Face) plus synthetic policy documents for a fictional company. Dataset licence is checked before use and noted in `evals/golden/README.md`. No real customer data.

## License

MIT
