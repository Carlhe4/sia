resource "aws_ecs_cluster" "main" {
  #checkov:skip=CKV_AWS_65:Container Insights is billed per metric; basic CloudWatch metrics and logs are enough for a demo service
  name = "sia"

  # Container Insights costs extra per metric; basic CloudWatch metrics are enough for a demo.
  setting {
    name  = "containerInsights"
    value = "disabled"
  }
}

resource "aws_ecs_task_definition" "app" {
  family                   = "sia"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.task_cpu
  memory                   = var.task_memory
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64" # cheaper than x86, and matches images built on Apple silicon
  }

  container_definitions = jsonencode([{
    name                   = "sia"
    image                  = "${aws_ecr_repository.app.repository_url}:${var.image_tag}"
    essential              = true
    readonlyRootFilesystem = true # the app never writes to disk

    portMappings = [{
      containerPort = var.app_port
      protocol      = "tcp"
    }]

    environment = [
      { name = "SIA_HOST", value = "0.0.0.0" },
      { name = "PORT", value = tostring(var.app_port) },
      # Model prices per million tokens, for per-step cost tracking. Configuration, not secrets.
      { name = "SIA_PRICE_SMALL_IN", value = tostring(var.model_prices.small_in) },
      { name = "SIA_PRICE_SMALL_OUT", value = tostring(var.model_prices.small_out) },
      { name = "SIA_PRICE_LARGE_IN", value = tostring(var.model_prices.large_in) },
      { name = "SIA_PRICE_LARGE_OUT", value = tostring(var.model_prices.large_out) },
    ]

    # Injected by ECS at start from SSM; never stored in the task definition itself.
    secrets = [
      for env_name, arn in local.ssm_parameter_arns : { name = env_name, valueFrom = arn }
    ]

    healthCheck = {
      command     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${var.app_port}/health', timeout=3)"]
      interval    = 30
      timeout     = 5
      retries     = 3
      startPeriod = 15
    }

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "sia"
      }
    }
  }])
}

resource "aws_ecs_service" "app" {
  #checkov:skip=CKV_AWS_333:Deliberate lean topology (spec 003): no NAT or load balancer; inbound limited to one CIDR by the security group, plus API-key auth
  name            = "sia"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.app.arn
  desired_count   = 0 # off by default; `scripts/cloud.sh up` starts it
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.public[*].id
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = true # lean topology: no NAT gateway, see network.tf
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true # a release that fails its health check rolls back automatically
  }

  # Terraform creates the service; day-to-day changes happen outside it:
  # deploys register new task definition revisions (step 6) and scripts/cloud.sh scales up/down.
  lifecycle {
    ignore_changes = [task_definition, desired_count]
  }
}
