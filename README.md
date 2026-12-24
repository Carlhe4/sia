# Self-Improving Agents (SIA)

A LangGraph agent system that triages and answers customer-support tickets, with an eval suite that measures every prompt or graph change and a human who approves every risky action.

## Results

Model: `claude-haiku-5-5` for every agent. All numbers are from real runs recorded in [`evals/report/history.jsonl`](evals/report/history.jsonl).

| | Baseline (Triage v1, Resolver v1) | Current (Triage v2, Resolver v2) |
|---|---|---|
| Pass rate, 42 golden + regression cases | 29/42 (69.0%) | **41/42 (97.6%)**, in all 7 runs |
| Risky tickets that skipped human approval | not recorded | **0** |
| Cost per full run (42 tickets) | €0.016 | €0.017 |
| Average latency per ticket | 2.5 s | 2.6 s |
| **Sealed holdout**, 24 harder cases, 1 run | — | **20/24 (83.3%)**, 2 missed approvals |

The holdout set is never seen while tuning prompts, so it shows how well the fixes generalise. The drop from 97.6% to 83.3% is the honest gap, and the 2 missed approvals are the next thing to fix.

## What I learned

- **Fix the cause before adding agents.** I built three multi-agent patterns and compared them with a one-rule prompt fix on the same 42 cases (2 runs each, [spec 004](docs/specs/004-orchestration-patterns.md)). The single agent won:

  | Configuration | Pass rate | Model calls/ticket | Cost vs single | Latency |
  |---|---|---|---|---|
  | **Single agent, Resolver v2 (prompt fix)** | **97.6%** | 2.0 | 1.0× | 2.6 s |
  | Best of 3 drafts + selector | 94.0% | 5.0 | 2.6× | 3.9 s |
  | Builder + verifier | 88.1% | 3.8 | 1.9× | 4.8 s |
  | 3 parallel specialist reviewers | 88.1% | 6.7 | 2.8× | 4.8 s |

  The patterns ran on Resolver v1, whose failures were mostly one repeated phrase ("I've submitted a refund…"). Re-run on top of Resolver v2, best of 3 only tied the single agent (97.6%) at 2.7× the cost.
- **Check the checker and the labels, not just the model.** The very first run scored 25/42; some of those failures were a bug in my checker, and one was a wrong label where the model was right. Details in [postmortem 001](docs/log/001-triage-over-escalation.md).
- **Business rules belong in code.** Triage v2 moved the €50 refund limit out of the prompt into [`policy.py`](src/sia/policy.py) and told the model a question is not a risk. Correct "needs human approval" decisions went from 71.4% to 97.6%.

## How it works

Generated from the code with `uv run sia-graph`. Solid arrows always happen; dotted arrows are the Supervisor's routing decisions.

```mermaid
graph TD;
	__start__([<p>__start__</p>]):::first
	supervisor(supervisor)
	triage(triage)
	human_approval(human_approval)
	finalize(finalize)
	escalate(escalate)
	resolver(resolver)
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

| Step | Job |
|---|---|
| **Supervisor** | Plain code, not a model. Routes each step and escalates when the step or cost budget runs out |
| **Triage** (LLM) | Classifies intent, urgency and risk |
| **Resolver** (LLM) | Drafts the reply and *proposes* an action (refund, account change). It cannot execute anything |
| **Policy** (code) | Raises risk for refunds over €50 and account changes; can only raise risk, never lower it |
| **Human approval** | LangGraph `interrupt`: a person approves or rejects risky actions before anything happens |

Every eval run checks 7 things per ticket: completed, intent, approval decision, action, amount, no promise of an unapproved action, and no prompt leak. Ticket text is treated as untrusted input; prompt-injection cases are part of the suite. Every failure found in a trace becomes a regression case.

## Deployment

Runs as a container on **AWS ECS Fargate** (ARM64, `eu-north-1`), all infrastructure in **Terraform** ([`infra/`](infra/), design in [spec 003](docs/specs/003-cloud-deployment.md)).

- **GitHub OIDC, no stored AWS keys.** Each push to `main` runs lint, types and tests, then [`deploy.yml`](.github/workflows/deploy.yml) gets short-lived credentials for a role that only the `main` branch of this repo can assume, pushes the image to ECR and updates the ECS service.
- **Least privilege.** The running app has no AWS permissions; API keys live in SSM Parameter Store and are injected at container start.
- **Scanned in CI.** `terraform fmt`, `terraform validate` and Checkov on the Terraform and Dockerfile.
- **Off by default.** `scripts/cloud.sh up` / `down` starts and stops the one task, so it costs almost nothing when idle.

The eval suite is not run in CI yet (it needs an API key as a repo secret); `uv run sia-eval --gate` is run by hand before and after each prompt, model or graph change.

## Run it locally

```bash
uv sync
uv run pytest -q                                  # unit tests, no API key needed
uv run sia examples/refund_request.json --fake    # offline demo with canned answers
cp .env.example .env                              # add ANTHROPIC_API_KEY, then:
uv run sia-eval                                   # score all 42 cases (about €0.02)
```

Eval cases and the labelling guide: [`evals/README.md`](evals/README.md). Decisions and next steps: [`docs/ROADMAP.md`](docs/ROADMAP.md).

## License

MIT
