#!/usr/bin/env bash
# Operate SIA on AWS.
#
#   scripts/cloud.sh push     build the ARM64 image and push it to ECR, tagged with the git SHA
#   scripts/cloud.sh up       start the service (1 task) and print its public IP
#   scripts/cloud.sh down     stop the service (0 tasks): no compute or public IP charges
#   scripts/cloud.sh ip       public IP of the running task
#   scripts/cloud.sh status   desired / running / pending task counts
#   scripts/cloud.sh logs     follow the last 15 minutes of logs
set -euo pipefail

REGION="${AWS_REGION:-eu-north-1}"
CLUSTER="sia"
SERVICE="sia"
REPO_NAME="sia"

aws_() { aws --region "$REGION" --no-cli-pager "$@"; }

task_ip() {
  local task eni
  task=$(aws_ ecs list-tasks --cluster "$CLUSTER" --service-name "$SERVICE" \
    --desired-status RUNNING --query 'taskArns[0]' --output text)
  if [[ -z "$task" || "$task" == "None" ]]; then
    echo "No running task. Start one with: scripts/cloud.sh up" >&2
    return 1
  fi
  eni=$(aws_ ecs describe-tasks --cluster "$CLUSTER" --tasks "$task" \
    --query "tasks[0].attachments[0].details[?name=='networkInterfaceId'].value | [0]" --output text)
  aws_ ec2 describe-network-interfaces --network-interface-ids "$eni" \
    --query 'NetworkInterfaces[0].Association.PublicIp' --output text
}

case "${1:-}" in
  push)
    if [[ -n "$(git status --porcelain)" ]]; then
      echo "Uncommitted changes. Commit first, so the image tag matches a real commit." >&2
      exit 1
    fi
    account=$(aws_ sts get-caller-identity --query Account --output text)
    registry="$account.dkr.ecr.$REGION.amazonaws.com"
    tag=$(git rev-parse --short HEAD)
    image="$registry/$REPO_NAME:$tag"
    aws_ ecr get-login-password | docker login --username AWS --password-stdin "$registry"
    docker build --platform linux/arm64 -t "$image" .
    docker push "$image"
    echo
    echo "Pushed $image"
    echo "Set image_tag = \"$tag\" in infra/main/terraform.tfvars"
    ;;
  up)
    aws_ ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --desired-count 1 >/dev/null
    echo "Starting... (usually 1-2 minutes)"
    aws_ ecs wait services-stable --cluster "$CLUSTER" --services "$SERVICE"
    ip=$(task_ip)
    echo "Running at http://$ip:8000   (docs: http://$ip:8000/docs)"
    ;;
  down)
    aws_ ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --desired-count 0 >/dev/null
    echo "Stopping. No compute or public IP charges once the task has stopped."
    ;;
  ip)
    task_ip
    ;;
  status)
    aws_ ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" \
      --query 'services[0].{desired:desiredCount,running:runningCount,pending:pendingCount,taskDefinition:taskDefinition}' \
      --output table
    ;;
  logs)
    aws_ logs tail /ecs/sia --since 15m --follow
    ;;
  *)
    sed -n '2,10p' "$0"
    exit 1
    ;;
esac
