---
name: eval-experiment
description: Run a before/after eval experiment for a prompt, model or graph change and report the comparison. Use whenever a change could affect agent behaviour.
---

# Eval experiment

1. Confirm the working tree is clean enough to attribute results (`git status`). Note the current baseline from `evals/baseline.json` (score, golden, regression, by_check).
2. Run the **before** measurement on the current default: `uv run sia-eval`. If the change is a new prompt version, don't edit defaults yet.
3. Run the **after** measurement:
   - prompt change: `SIA_PROMPT_<AGENT>=vN uv run sia-eval`
   - code/graph change: apply it, then `uv run sia-eval`
4. If the difference is small (≤2 cases) or surprising, run both sides once more. Results are non-deterministic.
5. For every case that changed status, read the actual reply in `evals/results/<latest>.json` before concluding. Classify each failure as: model error, checker bug, or label error.
6. Report a table: score, golden, regression, each check's rate, number of unnecessary approvals, number of **missed** approvals (must stay 0), cost, avg latency, tokens.
7. Recommend keep or discard. Only if kept and Carl agrees: update `DEFAULT_VERSIONS` (or the code), run `uv run sia-eval --save-baseline`, and suggest a commit message that includes the before → after score.
8. Suggest `/postmortem` if the change fixes a documented failure.
