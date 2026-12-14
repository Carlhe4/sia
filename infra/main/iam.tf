# Three roles, each with only what it needs (spec 003, "IAM (least privilege)").
# The GitHub deploy role comes in step 6.

data "aws_iam_policy_document" "ecs_tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }

    # Confused-deputy protection: only ECS in this account and region may assume these roles.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:${data.aws_partition.current.partition}:ecs:${var.region}:${data.aws_caller_identity.current.account_id}:*"]
    }
  }
}

# --- Task execution role: used by ECS itself to start the container ---------------

resource "aws_iam_role" "task_execution" {
  name               = "sia-task-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

data "aws_iam_policy_document" "task_execution" {
  # AWS requires "*" for this one action: an auth token isn't tied to a repository.
  statement {
    sid       = "EcrAuthToken"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid = "PullImageFromThisRepoOnly"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:GetDownloadUrlForLayer",
      "ecr:BatchGetImage",
    ]
    resources = [aws_ecr_repository.app.arn]
  }

  statement {
    sid       = "WriteToThisLogGroupOnly"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*"]
  }

  # The two SecureString parameters use the AWS-managed key (alias/aws/ssm),
  # so no separate kms:Decrypt grant is needed.
  statement {
    sid       = "ReadTheTwoSecretsOnly"
    actions   = ["ssm:GetParameters"]
    resources = values(local.ssm_parameter_arns)
  }
}

resource "aws_iam_role_policy" "task_execution" {
  name   = "sia-task-execution"
  role   = aws_iam_role.task_execution.id
  policy = data.aws_iam_policy_document.task_execution.json
}

# --- Task role: what the running app may do in AWS. Nothing, for now. -------------

resource "aws_iam_role" "task" {
  name               = "sia-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}
