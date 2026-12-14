variable "region" {
  description = "AWS region for all SIA infrastructure."
  type        = string
  default     = "eu-north-1"
}

variable "allowed_cidr" {
  description = "The only network allowed to reach the API, e.g. \"203.0.113.7/32\". Usually your own public IP with /32."
  type        = string

  validation {
    condition     = can(cidrhost(var.allowed_cidr, 0)) && var.allowed_cidr != "0.0.0.0/0"
    error_message = "allowed_cidr must be a valid CIDR and must not be 0.0.0.0/0."
  }
}

variable "alert_email" {
  description = "Email address that receives budget alerts."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be a valid email address."
  }
}

variable "monthly_budget_usd" {
  description = "Monthly AWS budget in USD. Alerts at 50% and 100% actual, and 100% forecast."
  type        = number
  default     = 5
}

variable "app_port" {
  description = "Port the container listens on."
  type        = number
  default     = 8000
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "image_tag" {
  description = "Image tag to deploy (the git commit SHA pushed by scripts/cloud.sh push)."
  type        = string
}

variable "task_cpu" {
  description = "Fargate task CPU units (256 = 0.25 vCPU)."
  type        = number
  default     = 256
}

variable "task_memory" {
  description = "Fargate task memory in MiB."
  type        = number
  default     = 512
}

variable "github_oidc_sub_prefix" {
  description = "Subject prefix GitHub puts in OIDC tokens for this repository (immutable format with owner and repo IDs)."
  type        = string
  default     = "repo:Carlhe4@128396093/sia@1495478402"
}

variable "model_prices" {
  description = "Model prices per million tokens (USD, from the provider's pricing page; used as approximate EUR)."
  type = object({
    small_in  = number
    small_out = number
    large_in  = number
    large_out = number
  })
  default = {
    small_in  = 0.10
    small_out = 0.50
    large_in  = 2
    large_out = 10
  }
}

variable "availability_zones" {
  description = "Exactly two availability zones for the public subnets."
  type        = list(string)
  default     = ["eu-north-1a", "eu-north-1b"]

  validation {
    condition     = length(var.availability_zones) == 2
    error_message = "Provide exactly two availability zones."
  }
}
