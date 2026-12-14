# Spec 003 — Cloud deployment (M3)

**Status:** done (2026-12-14) · **Author:** Carl · **Date:** 2026-12-14

## Goal

Run SIA as a real service on AWS, deployed from GitHub without stored keys, secured by default, and costing close to nothing when idle.

## Why now

So far SIA only runs on a laptop. Deploying it end to end (container, infrastructure as code, keyless CI/CD, least-privilege IAM) gives every later milestone a real environment and builds on existing AWS experience. See `docs/ROADMAP.md`.

## Scope

**In**
- FastAPI service wrapping the existing graph: submit a ticket, list pending approvals, approve or reject, get a run
- Docker image (ARM64, non-root, multi-stage with uv)
- Terraform for all AWS resources, remote state in S3
- GitHub Actions: build → push to ECR → deploy to ECS, authenticated with OIDC
- Security scan of Terraform in CI (Checkov)
- Scale-to-zero and full tear-down commands
- Budget alarm

**Out (later milestones)**
- Persistent state (Postgres): pending approvals are lost if the task restarts. Acceptable for a demo; documented.
- HTTPS with a custom domain, load balancer, autoscaling
- Amazon Bedrock as model provider (possible M3.5: adds a second provider to the model layer)
- Eval gate in the deploy pipeline

## Design

```mermaid
flowchart LR
    Dev[git push main] --> GHA[GitHub Actions]
    GHA -- OIDC, no keys --> Role[IAM deploy role]
    Role --> ECR[(ECR image)]
    Role --> ECS[ECS service update]
    subgraph VPC eu-north-1
      subgraph Public subnet
        Task[Fargate task ARM64<br/>FastAPI + LangGraph]
      end
    end
    ECS --> Task
    SSM[(SSM Parameter Store<br/>SecureString)] -- API keys at start --> Task
    Task --> Logs[(CloudWatch Logs<br/>7-day retention)]
    Task -- HTTPS out --> Anthropic[Anthropic API]
    Me[Carl's IP only] -- X-API-Key --> Task
```

### Cost-driven architecture decision (ADR 009)

Approximate list prices (us-east-1, USD; eu-north-1 is similar):

| Component | Price | 24/7 per month |
|---|---|---|
| NAT gateway | $0.045/hour + $0.045/GB | ≈ $32 |
| Application Load Balancer | $0.0225/hour + LCU | ≈ $16–22 |
| Fargate 0.25 vCPU / 0.5 GB, x86 | $0.04048 per vCPU-hour, $0.004445 per GB-hour | ≈ $9 |
| Fargate same size, ARM | $0.03238 per vCPU-hour, $0.00356 per GB-hour | ≈ $7 |
| Public IPv4 address | $0.005/hour | ≈ $3.60 |

**Decision — "lean demo" topology:** one Fargate ARM task in a public subnet with a public IP, no NAT gateway, no load balancer. The security group allows inbound port 8000 **only from Carl's IP**; every request also needs an API key header. Service runs only when demoing (`desired_count = 0` otherwise).

- Running: ≈ $0.015/hour (task + IP). Idle: no compute, no IP; ECR storage and state bucket cost cents.
- **Production alternative (documented, not built):** private subnets + NAT or VPC endpoints + ALB with TLS + WAF ≈ $50+/month before traffic. The README explains the trade-off; this is a deliberate decision, not an oversight.

### Secrets

SSM Parameter Store `SecureString` (standard tier) for `ANTHROPIC_API_KEY` and `SIA_API_KEY`, injected into the task by ECS. Values are set once from the CLI, never in Terraform files or state. The task execution role can read only those two parameters.

### IAM (least privilege)

| Role | Can do | Trusted by |
|---|---|---|
| Task execution role | Pull from this ECR repo, write to this log group, read the two SSM parameters | ECS tasks |
| Task role | Nothing (the app needs no AWS API access yet) | ECS tasks |
| GitHub deploy role | Push to this ECR repo, register task definitions, update this ECS service, pass the two roles above | GitHub OIDC, **only** `repo:Carlhe4/sia:ref:refs/heads/main` |

No IAM users, no access keys anywhere.

### API

| Method | Path | Does |
|---|---|---|
| GET | `/health` | Liveness, no auth |
| POST | `/tickets` | Run a ticket; returns `run_id`, status, draft, steps, cost |
| GET | `/runs/{run_id}` | Current state of a run |
| GET | `/approvals` | Runs waiting for a human |
| POST | `/runs/{run_id}/approve` | Approve; resumes the graph |
| POST | `/runs/{run_id}/reject` | Reject with a comment; resumes the graph |

All except `/health` require header `X-API-Key`.

### Terraform layout

```
infra/
  bootstrap/        # one-time, local: S3 state bucket (versioned, encrypted, public access blocked)
  main/
    network.tf      # VPC, 2 public subnets, IGW, security group
    ecr.tf          # repository, scan on push, lifecycle: keep last 10 images
    ecs.tf          # cluster, task definition (ARM64), service
    iam.tf          # three roles above
    github_oidc.tf  # OIDC provider + deploy role
    ssm.tf          # parameter references (values set outside Terraform)
    logs.tf         # log group, 7-day retention
    budget.tf       # monthly budget with email alert
    variables.tf / outputs.tf / versions.tf
```

## Success criteria (decide before building)

1. `curl` to `/health` and one full ticket with approval works against the cloud service.
2. **No long-lived AWS credentials** anywhere: not in GitHub secrets, not in the repo, not on the task.
3. Deploy role trusted only from `main` of this repo; no `"Action": "*"` or `"Resource": "*"` except where AWS requires it (documented inline).
4. Checkov passes in CI, or every skipped check has a written reason.
5. Inbound access limited to one IP; API key required.
6. Idle cost < $1/month; running cost < $0.05/hour; budget alarm at $5/month (AWS Budgets is USD-only).
7. `git push` to running new version in < 10 minutes, with a smoke test on `/health`.
8. `make down` (or documented command) leaves nothing that bills hourly.
9. Local behaviour unchanged: all tests pass, eval score within normal variation of the baseline.

## How we'll measure

- Criteria 1, 5, 7: manual `curl` against the running task. GitHub's runners can't reach the service (inbound is limited to one IP), so the post-deploy smoke test stays manual by design.
- Criteria 2–4: `checkov -d infra/`, review of IAM JSON in `terraform plan`, GitHub secrets page screenshot (no AWS keys).
- Criterion 6: AWS Cost Explorer after 3 days, plus the budget alarm.
- Criterion 9: `uv run pytest -q` and `uv run sia-eval --gate`.

## Risks

| Risk | Mitigation |
|---|---|
| Forgetting to scale down → surprise bill | Budget alarm at $5; `make down`; default `desired_count = 0` |
| Public IP changes (home/school network) | `my_ip` is a Terraform variable; one command to update |
| API key leaked | Rotate in SSM, restart task; key never in Terraform state |
| Pending approvals lost on restart | Documented; Postgres checkpointer in a later milestone |
| OIDC misconfiguration letting other repos assume the role | Trust policy pinned to repo + branch; tested with a branch push that must fail |

## Steps (each one small and committable)

1. FastAPI service + tests with `FakeClient` (local only)
2. Dockerfile; run the container locally against the real API
3. `infra/bootstrap`: state bucket
4. `infra/main`: network, ECR, logs, SSM references, budget
5. IAM + ECS task definition + service (desired count 0), first manual deploy
6. GitHub OIDC provider + deploy role + deploy workflow
7. Checkov in CI; fix or justify findings
8. Smoke script, `make up` / `make down`, README section with the cost table and architecture diagram

## Prerequisites (Carl)

- AWS account with MFA on root and an admin identity for local `terraform apply` (IAM Identity Center or an admin role; no root access keys)
- AWS CLI v2 and Terraform ≥ 1.10 installed (`aws --version`, `terraform version`)
- Docker Desktop running

## Results

| # | Criterion | Result |
|---|---|---|
| 1 | `/health` and a full ticket with approval work in the cloud | ✅ Refund ticket → `awaiting_approval` → approve → `done`; password reset → `done` without approval |
| 2 | No long-lived AWS credentials | ✅ GitHub uses OIDC; the task gets secrets from SSM at start; no keys in the repo or in GitHub secrets |
| 3 | Least-privilege IAM | ✅ Only AWS-required wildcards (`ecr:GetAuthorizationToken`, ECS task definition actions), documented inline. The local Terraform user's policy still allows `ecs:*` (noted as a hardening item) |
| 4 | Checkov passes or skips are justified | ✅ 117 passed, 0 failed, 10 skipped with written reasons. Dockerfile: 70 passed |
| 5 | Inbound limited to one IP, API key required | ✅ Security group allows one /32; request without key → `401` |
| 6 | Idle < $1/month, running < $0.05/hour, budget alarm | ✅ Running ≈ $0.015/hour by list price; budget at $5 (AWS Budgets is USD-only). Idle cost to be confirmed in Cost Explorer after a few days |
| 7 | Push to running version < 10 minutes | ✅ Deploy workflow 2m10s (tests, ARM64 build, push, new task definition, service update) |
| 8 | Stopping leaves nothing billing hourly | ✅ `cloud.sh down` → 0 tasks, so no compute or public IP. Full `terraform destroy` not exercised yet |
| 9 | Local behaviour unchanged | ✅ All tests pass; no agent or prompt changes in this milestone |

### What went wrong, and what it taught

- **Permission gap mid-apply.** The Terraform user couldn't manage Budgets or Logs; 13 of 15 resources were created and recorded, the next apply created the rest. Fixed with a scoped customer-managed policy (`infra/bootstrap/terraform-user-policy.json`) instead of admin rights.
- **IAM Access Analyzer flagged `iam:PassRole` on `role/sia-*`.** Rewritten to the two exact task roles, only to `ecs-tasks.amazonaws.com`.
- **Inline user policies are limited to 2,048 characters.** Moved to a customer-managed policy.
- **OIDC trust failed with "Not authorized to perform sts:AssumeRoleWithWebIdentity".** The repository uses GitHub's immutable subject format (`repo:Owner@<id>/repo@<id>:…`). The trust policy now matches on IDs, which is stricter than names: a renamed or re-created repository can't match.
- **Cost showed €0 in the cloud.** Prices only existed in the local `.env`; now passed as task environment variables by Terraform.
- **Terraform vs. pipeline ownership.** Terraform owns the task definition's shape (roles, secrets, sizing, config); the pipeline only swaps the image. The service ignores `task_definition` and `desired_count` drift by design.
