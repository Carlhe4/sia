resource "aws_cloudwatch_log_group" "app" {
  #checkov:skip=CKV_AWS_158:Log groups are encrypted at rest by default; a customer-managed KMS key adds cost with no compliance requirement
  #checkov:skip=CKV_AWS_338:7-day retention is deliberate: logs can contain ticket text, so data minimisation beats long retention for a demo
  name              = "/ecs/sia"
  retention_in_days = 7
}
