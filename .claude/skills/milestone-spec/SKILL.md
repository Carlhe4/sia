---
name: milestone-spec
description: Write a one-page spec for the next milestone in docs/specs/ before any code, with success criteria decided up front. Use at the start of every milestone.
---

# Milestone spec

1. Read `docs/ROADMAP.md` for the milestone's scope and the reasons behind it, and `docs/ARCHITECTURE.md` for constraints.
2. Create `docs/specs/NNN-short-slug.md` (NNN = milestone number) with:
   - **Goal** — one or two sentences: what question does this milestone answer or what capability does it add?
   - **Why now** — link to the relevant decisions in the roadmap.
   - **Scope** — in / explicitly out.
   - **Design** — components, data flow, files to add or change. Keep it short; diagrams in mermaid if useful.
   - **Success criteria** — measurable, decided before building (eval score, missed approvals = 0, cost ceiling, latency, tests, security properties). For infra: e.g. no long-lived keys, least-privilege IAM, budget alarm, tear-down works.
   - **How we'll measure** — exact commands, number of runs.
   - **Risks and mitigations** — including cost.
   - **Steps** — 5–10 small, separately committable steps.
3. Ask Carl to review and adjust the success criteria before starting step 1.
4. When the milestone finishes, update the spec with actual results and update `docs/ROADMAP.md`.
