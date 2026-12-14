# Spec 006 — Agents that message you (M6)

**Status:** draft for review · **Author:** Carl · **Date:** 2026-12-14

## Goal

The system reports to its human and asks for decisions where the human already is: Slack, on the laptop or phone. No terminal, no API calls, no copying output.

## Why now

- Human approval exists (`interrupt` in the graph), but the only way to answer it is the API or the CLI. In practice nobody would.
- Eval results live in a terminal. Every run ends with a person copying text around.
- The Coach agent (later) will propose changes. It needs a channel to ask "merge this?" too.
- This is the visible part of human-in-the-loop orchestration: agents work, report and ask; a person decides from anywhere.

## Scope

In:
- **Approvals in Slack:** a run that reaches human approval posts a message with Approve and Reject buttons. Reject asks for a comment, which goes back to the Resolver.
- **Outcome in the thread:** final status (done, escalated) posted under the original message; the message is updated with who decided and when.
- **Escalations:** budget or attempt limits hit → a message explaining why.
- **Eval reports:** `sia-eval --notify` posts score, change vs baseline, failing case IDs, cost. Holdout runs post scores only.
- **A `Notifier` interface** with three implementations: Slack, console (default, prints), fake (tests).

Out:
- Cloud deployment of the Slack bot (runs locally first)
- Persistent checkpoints: pending approvals are lost if the process restarts (in-memory today). Noted as a risk, fixed in a later milestone with a database checkpointer
- Free-text chat with the agents ("why did you do that?"): later
- Telegram, email, Teams: the interface allows them, not built now

## Design

```
graph reaches human_approval ──► Notifier.request_approval(run)
                                       │
                         Slack message: ticket, risk, draft, action, cost
                         [Approve]  [Reject → comment]
                                       │  (Socket Mode, no public URL)
Slack button click ──► allowlist check ──► resume graph (same code path as the API)
                                       │
                         thread reply: final status; message shows "Approved by Carl 15:20"
```

- **Slack app in Socket Mode** (`slack-bolt`): the app opens an outbound websocket, so it runs on the laptop with no public URL, no tunnel and nothing exposed.
- **One resume path:** Slack buttons, the API and the CLI all call the same `decide(run_id, decision, comment, approver)` function. No second implementation of approval logic.
- **Approval message contents:** ticket text (trimmed), intent, risk and the reason it needs approval (e.g. "refund 79 EUR > 50 EUR limit"), the draft reply, the proposed action, cost so far, run ID.
- **Audit:** every decision is stored in the run state with approver, decision, comment and timestamp.

### Security

- Tokens (`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`) only in `.env` locally and SSM later. Never in code, logs or messages.
- **Allowlist:** only Slack user IDs in `SIA_APPROVERS` can decide. Anyone else gets a private "not allowed" reply and the attempt is logged.
- **Idempotent:** a second click, or a click after the run moved on, does nothing and says so.
- Ticket text is untrusted: rendered as plain text in Slack (no mentions, no links unfurled, no markdown injection).
- Least privilege Slack scopes: `chat:write` only (plus what Socket Mode requires).

## Success criteria

1. A ticket that needs approval appears in Slack **within 5 seconds** of reaching the approval step, with everything needed to decide without opening anything else
2. **Approve and Reject work from the phone.** Reject with a comment sends the comment to the Resolver, and the new draft comes back for approval
3. **Only allowlisted users can decide**; tested
4. **Double clicks and late clicks change nothing**; tested
5. `sia-eval --notify` posts a summary; `--set hard_holdout --notify` posts scores only
6. Everything works without Slack (console notifier by default); CI needs no Slack token
7. No token appears in code, logs or Slack messages

## How we'll measure

- Unit tests with the fake notifier: message contents, allowlist, idempotency, reject → resume → new draft
- Manual end-to-end: 5 real tickets through Slack from the phone (2 approve, 2 reject with comments, 1 from a non-allowlisted test user); time from approval step to message
- Screenshot of the Slack flow for the README

## Risks

| Risk | Mitigation |
|---|---|
| Process restart loses pending approvals | Known; message says when an approval can no longer be resumed; database checkpointer later |
| Someone else in the workspace approves | Allowlist by user ID, tested |
| Prompt injection via ticket text shown in Slack | Plain-text rendering, no unfurls |
| Slack outage blocks approvals | API and CLI approval paths still work |

## Steps

1. Spec review (this file)
2. Carl: free Slack workspace + Slack app (Socket Mode), tokens into `.env`, his user ID
3. `Notifier` interface + console and fake notifiers + `decide()` shared resume path, with tests
4. Slack notifier and button handlers, with tests
5. `sia-eval --notify`
6. Manual end-to-end from the phone; README section with a screenshot
7. Results

## Results

_Filled in when the milestone finishes._
