resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/sia"
  retention_in_days = 7
}
