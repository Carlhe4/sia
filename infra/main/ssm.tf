# Secrets live in SSM Parameter Store as SecureString. Their VALUES are never in
# Terraform (not in code, not in state): they're created once from the CLI.
# Terraform only knows the names and ARNs, to grant read access in step 5.
#
#   aws ssm put-parameter --region eu-north-1 --type SecureString \
#     --name /sia/anthropic_api_key --value "<your key>"
#   aws ssm put-parameter --region eu-north-1 --type SecureString \
#     --name /sia/api_key --value "<your SIA_API_KEY>"

locals {
  ssm_parameters = {
    ANTHROPIC_API_KEY = "/sia/anthropic_api_key"
    SIA_API_KEY       = "/sia/api_key"
  }

  ssm_parameter_arns = {
    for env_name, param in local.ssm_parameters :
    env_name => "arn:${data.aws_partition.current.partition}:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter${param}"
  }
}
