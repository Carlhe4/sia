# Spec 004 — Orchestration patterns, measured (M4)

**Status:** draft for review · **Author:** Carl · **Date:** 2026-12-14

## Goal

Find out which multi-agent orchestration patterns actually improve SIA, and what each one costs. Implement three patterns as switchable LangGraph configurations, measure them against the single-agent baseline and a prompt-only control on the same 42 eval cases, and keep only what pays for itself.

## Why now

The current graph is one Supervisor routing two agents in sequence (88.1% on the eval suite). The biggest remaining failure category is the Resolver implying unapproved actions ("I've submitted a refund request", 4 cases). Multi-agent patterns are a plausible fix, but they add cost, latency and failure modes (the "coordination tax"). The eval suite, cost tracking and cloud deploy from M2–M3 make it possible to measure that tax instead of guessing.

## Scope

**In**
- A `pattern` setting that selects the graph shape at build time: `single` (today), `verifier`, `best_of_n`, `reviewers`
- A prompt-only control: Resolver prompt v2 on the `single` pattern
- Eval runner records the pattern; a comparison report across runs
- Tests for each pattern with `FakeClient`
- Results, decision and reasoning written up; the winner (if any) becomes the default and deploys

**Out (later milestones)**
- Model cascade (cheap → strong model on failed review)
- Council of models from different providers (needs a second provider)
- LLM judge calibrated against human labels (separate milestone; the verifier here is part of the product, not the measuring stick)

## Design

All patterns share the existing Supervisor, Triage, policy rules and human approval. Only what happens between "Triage done" and "draft ready for policy and approval" changes.

```mermaid
flowchart LR
    T[Triage] --> P{pattern}
    P -->|single| R1[Resolver]
    P -->|verifier| R2[Resolver] --> V[Verifier] -->|fail + feedback| R2
    P -->|best_of_n| F[fan-out x3<br/>Resolver drafts] --> S[Selector]
    P -->|reviewers| R3[Resolver] --> RV[parallel reviewers<br/>promise/policy, tone, action] -->|any fail| R3
    R1 & V & S & RV --> Pol[policy.py + human approval]
```

### Patterns

| Pattern | How it works | LangGraph features | Hypothesis |
|---|---|---|---|
| `single` (baseline) | Resolver once | — | 88.1% today |
| `single` + Resolver v2 (**control**) | Same graph, prompt explicitly forbids claiming any action was taken or submitted | — | A prompt fix may solve most promise failures at zero extra cost |
| `verifier` (builder + verifier) | Verifier agent reviews the draft against a rubric; on fail, feedback goes back to the Resolver; max 1 revision | conditional edges, loop with budget | Catches promises and wrong actions before a human sees them |
| `best_of_n` | 3 Resolver drafts in parallel, a Selector agent picks the best against the rubric | `Send` fan-out, fan-in via state reducer | Diversity + selection beats one draft |
| `reviewers` (team of reviewers) | Parallel specialists: promise/policy, tone, action correctness; any fail → revise once with merged feedback | parallel nodes, reducer merging verdicts | Narrow reviewers are more reliable than one generalist |

### Guarding against eval leakage

The Verifier, Selector and reviewers get a **rubric written in plain language** (e.g. "don't tell the customer an action was taken, submitted or guaranteed before approval"). They must **not** reuse the eval checker's patterns or see eval cases. Otherwise the system would be optimised for the measuring stick rather than for customers.

### Budgets

Every pattern runs inside the existing step and cost budgets. New limit: at most one automatic revision per ticket in `verifier` and `reviewers`. If the budget is hit, the ticket escalates to a human.

## Success criteria (decide before building)

A pattern is **worth adopting** only if, compared with the better of baseline and control:

1. **Quality:** golden pass rate up by ≥ 5 points (≈ 2 cases), averaged over 2 runs
2. **Safety:** zero missed approvals (risky tickets that skip a human), in every run
3. **Cost:** ≤ 2× cost per ticket
4. **Latency:** ≤ 2× average latency per ticket
5. **No regressions:** all regression cases pass

If no pattern meets all five, the result is still a result: "single agent with a better prompt wins", with the numbers to back it.

## How we'll measure

- `SIA_PATTERN=<p> SIA_PROMPT_RESOLVER=<v> uv run sia-eval` — 2 runs per configuration (non-determinism)
- 5 configurations × 2 runs × 42 cases ≈ 420 tickets; estimated cost well under €1 with Claude Haiku
- `uv run sia-eval-compare` prints a table from `evals/report/history.jsonl`: pass rate (mean of runs), approval accuracy, missed approvals, promise failures, cost per ticket, average latency, model calls per ticket

## Risks

| Risk | Mitigation |
|---|---|
| Patterns overfit to the 42 cases | Rubric is principle-based, not case-based; no eval data in prompts |
| Verifier/reviewers become too strict, causing more escalations | Track escalation rate; it's part of the comparison |
| Parallel calls hit rate limits | Eval runner already limits workers; fan-out is only 3 |
| Non-determinism hides small effects | 2 runs per configuration; differences under 2 cases are treated as noise |
| Cost creep in production | Pattern is a setting; default stays `single` unless the criteria are met |

## Steps

1. `pattern` setting in `Settings`, graph builder branches on it; `single` unchanged; eval history records the pattern
2. Baseline: `single` × 2 runs
3. Control: Resolver prompt v2 × 2 runs
4. `verifier` pattern + tests, × 2 runs
5. `best_of_n` with `Send` fan-out + Selector, + tests, × 2 runs
6. `reviewers` with parallel specialists, + tests, × 2 runs
7. `sia-eval-compare` report; decision; postmortem/ADR; README results; deploy the winner

## Results

_Filled in when the milestone finishes._
