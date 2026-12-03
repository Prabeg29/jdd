output "account_id" {
  value = local.account_id
}

# Goes in infra/backend.hcl, and in the main stack's terraform init in CI.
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
