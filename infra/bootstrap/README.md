# Bootstrap: Terraform state bucket

Run **once**, from your laptop, before anything in `infra/main`.

```bash
cd infra/bootstrap
terraform init
terraform plan      # review: 7 resources, all for one S3 bucket
terraform apply
terraform output -raw backend_config > ../main/backend.hcl
```

What it creates: one private S3 bucket for Terraform state, named
`sia-tfstate-<account-id>-<region>`, with versioning, encryption, an HTTPS-only policy,
public access fully blocked, and old versions expiring after 90 days. State locking uses
S3's native lock file (`use_lockfile`), so no DynamoDB table is needed.

This stack keeps its own state locally (`terraform.tfstate` here, gitignored). That is
the usual chicken-and-egg compromise: the bucket can't store the state of its own creation.
If the local state is lost, the bucket still exists and can be imported again.

`prevent_destroy` is on. Deleting the bucket requires removing that line on purpose.
