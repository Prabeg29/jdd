output "account_id" {
  value = local.account_id
}

# For running the main stack from a laptop: terraform init -backend-config="bucket=..."
output "state_bucket" {
  value = aws_s3_bucket.tfstate.bucket
}

# Set as the AWS_DEPLOY_ROLE_ARN variable on the GitHub "prod" environment.
output "deploy_role_arn" {
  value = aws_iam_role.deploy.arn
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

# The main stack sets this as permissions_boundary on every runtime role.
output "runtime_boundary_arn" {
  value = aws_iam_policy.runtime_boundary.arn
}
