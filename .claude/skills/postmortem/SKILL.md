---
name: postmortem
description: Write an engineering postmortem in docs/log/ for a failure that was found and fixed, using real eval numbers. Use after a fix is measured.
---

# Postmortem

1. Find the next number in `docs/log/` (`NNN-short-slug.md`). Use `docs/log/001-triage-over-escalation.md` as the format reference.
2. Sections: **What happened** (with the trace excerpt), **Root cause**, **Fix** (files and versions), **Evidence** (before/after table), **What I learned**.
3. Evidence must come from real runs: `evals/report/history.jsonl` and `evals/results/*.json`. Never estimate or round in a way that changes meaning. Include missed approvals (safety) and cost, not just score.
4. Leave **What I learned** as a placeholder for Carl to write in his own words, unless he dictates it.
5. Link the regression case id(s) and the commit that shipped the fix.
6. Keep it under one page. Plain language; someone new to the project should understand it in two minutes.
