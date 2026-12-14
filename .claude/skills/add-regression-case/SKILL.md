---
name: add-regression-case
description: Turn a failure found in a trace, eval run or human rejection into a labelled regression case. Use when a specific ticket behaved wrongly.
---

# Add a regression case

1. Get the facts: the ticket text, what the system did (intent, risk, approval, action, reply excerpt), and what it should have done. Ask Carl for anything missing.
2. Check `evals/README.md` labelling guide. Decide the expected outcome: `intent` (list), `needs_approval`, `action` (list), `amount_eur` if relevant. If the guide doesn't cover the case, propose a guide update and ask Carl.
3. Pick the next id `R-NNN` from `evals/cases/regression.jsonl`. Add one JSON line with `id`, `tags` (include `regression` and the failure type), `notes` (date + where it was found + one-line description), `ticket`, `expected`.
4. Validate: `uv run pytest -q tests/test_evals.py::test_case_files_are_valid`.
5. Confirm it reproduces: `uv run sia-eval --set regression --only R-NNN --no-history`. It should fail on the current default. If it passes, say so: the failure may be non-deterministic; run it 2–3 times.
6. Do not fix the behaviour in the same step. Suggest the fix as a separate experiment (`/eval-experiment`).
