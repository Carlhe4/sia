# Lean demo topology (see docs/specs/003-cloud-deployment.md, ADR 009):
# public subnets only, no NAT gateway, no load balancer. The task gets a public IP,
# and the security group allows inbound traffic from one CIDR only.

# Pinned explicitly so the subnet layout can't change when AWS adds or reorders zones.
locals {
  azs = var.availability_zones
}

resource "aws_vpc" "main" {
  #checkov:skip=CKV2_AWS_11:Flow logs add ingestion cost; acceptable risk for a demo with one inbound CIDR. Listed as a hardening option in the roadmap
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "sia" }
}

# Lock down the VPC's default security group: no rules at all.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id

  tags = { Name = "sia-default-locked" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = { Name = "sia" }
}

resource "aws_subnet" "public" {
  count = length(local.azs)

  vpc_id                  = aws_vpc.main.id
  availability_zone       = local.azs[count.index]
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, count.index)
  map_public_ip_on_launch = false # public IPs are assigned per task, explicitly

  tags = { Name = "sia-public-${local.azs[count.index]}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "sia-public" }
}

resource "aws_route_table_association" "public" {
  count = length(aws_subnet.public)

  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "app" {
  name        = "sia-app"
  description = "SIA API: inbound from one CIDR only, outbound HTTPS only"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "sia-app" }
}

resource "aws_vpc_security_group_ingress_rule" "app_from_allowed_cidr" {
  security_group_id = aws_security_group.app.id
  description       = "API access from the allowed network only"
  ip_protocol       = "tcp"
  from_port         = var.app_port
  to_port           = var.app_port
  cidr_ipv4         = var.allowed_cidr
}

# HTTPS out covers everything the task needs: Anthropic API, ECR, SSM, CloudWatch Logs.
# DNS to the VPC resolver is not filtered by security groups.
resource "aws_vpc_security_group_egress_rule" "app_https_out" {
  security_group_id = aws_security_group.app.id
  description       = "HTTPS to AWS APIs and the model provider"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}
