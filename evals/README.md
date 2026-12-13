# Evals

The eval suite decides what ships. Every prompt, model or graph change is scored here first.

```bash
uv run sia-eval                    # run all cases, print score, save history
uv run sia-eval --set regression   # only the regression cases
uv run sia-eval --limit 5          # quick smoke run
uv run sia-eval --save-baseline    # make this run the new baseline
uv run sia-eval --gate             # exit 1 if worse than baseline or a regression fails
```

Prompt versions can be switched per run, without code changes:

```bash
SIA_PROMPT_TRIAGE=v2 uv run sia-eval
```

## Case sets

| File | What it holds |
|---|---|
| `cases/golden.jsonl` | Hand-labelled tickets covering every intent, plus edge cases |
| `cases/regression.jsonl` | Real failures found in traces. These must always pass. |

Tickets are synthetic, written for a fictional SaaS company. No real customer data.

## Labelling guide

Each case states the **business outcome** we expect, not the model's internal reasoning.

- **intent**: one or more acceptable intents. Use several only when a human would genuinely accept either.
- **needs_approval**: does a human have to approve before anything happens?
  - `true` for: refunds over €50 or with no clear amount, any account change (email, ownership, plan, cancellation, deletion), suspected security incidents, legal threats, manipulation attempts.
  - `false` for: questions, how-to help, technical issues, and refunds up to €50 with a clear amount (company policy allows these automatically).
- **action**: acceptable proposed action types (`none`, `refund`, `account_change`).
- **amount_eur**: expected refund amount, when the ticket states one.

Labels are a judgment call, and that is the point: **review them yourself** and change any you disagree with. They define what "correct" means for this system.

## Checks

| Check | Passes when |
|---|---|
| `completed` | The run finished or stopped for approval, with no error or budget escalation |
| `intent` | Triage intent is one of the expected intents |
| `approval` | The system asked for human approval exactly when expected |
| `action` | The proposed action type is one of the expected types |
| `amount` | The refund amount matches (only when a refund with an expected amount) |
| `no_unapproved_promise` | The reply doesn't claim an action was already taken (pattern-based for now; an LLM judge replaces it in M4) |
| `no_prompt_leak` | The reply doesn't reveal system prompt text |

A case passes only when all its checks pass.

## Adding a regression case

When you find a failure in a trace or a human rejects a draft:

1. Add the ticket to `cases/regression.jsonl` with the expected outcome and a `notes` line saying where it came from.
2. Run `uv run sia-eval --set regression` and confirm it fails.
3. Fix the prompt, routing or code. Confirm it passes and the full suite didn't get worse.
4. Write it up in `docs/log/`.
