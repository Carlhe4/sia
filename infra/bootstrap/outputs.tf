output "state_bucket" {
  description = "Name of the Terraform state bucket. Used in infra/main/backend.hcl."
  value       = aws_s3_bucket.state.bucket
}

output "backend_config" {
  description = "Paste into infra/main/backend.hcl."
  value       = <<-EOT
    bucket       = "${aws_s3_bucket.state.bucket}"
    key          = "sia/main.tfstate"
    region       = "${var.region}"
    encrypt      = true
    use_lockfile = true
  EOT
}
