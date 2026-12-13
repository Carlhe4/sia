# 001 — Triage over-escalates help requests

**Status:** open · **Found:** 2026-12-13 · **Regression case:** `R-001`

## What happened

A customer asked for help because the password-reset email wasn't arriving. The Resolver proposed no action (`type: none`), but the run still stopped for human approval.

Trace (run `6c234513`):

```
triage    claude-haiku-5-5  prompt v1   910 in / 107 out   964 ms
          account_access/high: Customer is locked out and cannot receive a password
          reset email, which involves account credentials and security.
resolver  claude-haiku-5-5  prompt v1  1110 in / 257 out  1553 ms   action=none, risk=high
```

## Root cause

Triage prompt v1 defines high risk as anything involving "the customer's account or identity … or security issues". The model applied that literally: a *question* about passwords became a *security* ticket.

A second design problem: v1 also tells Triage to mark anything involving money as high risk. But refund limits are already enforced deterministically in `policy.py`. The prompt duplicated a rule that belongs in code, and made it stricter than company policy (refunds up to €50 are allowed automatically).

## Fix

Triage prompt v2 (`src/sia/prompts/triage.v2.md`):

- High risk only for concrete signals: security incidents, account data or ownership changes, legal threats, manipulation.
- Questions and how-to requests are explicitly low risk, even about passwords or 2FA.
- Money is not a risk signal for Triage; limits stay in code.

## Evidence

<!-- Fill in from your own runs: `uv run sia-eval` with v1, then with SIA_PROMPT_TRIAGE=v2 -->

| | Triage v1 | Triage v2 |
|---|---|---|
| Golden cases passed | _/40 | _/40 |
| Regression cases passed | _/2 | _/2 |
| `approval` check | _% | _% |
| Help requests sent to a human unnecessarily | _ | _ |
| Risky tickets that skipped approval | _ | _ |
| Cost per full run | €_ | €_ |

## What I learned

<!-- Your own words: what surprised you, what you'd do differently. -->
