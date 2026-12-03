output "account_id" {
  value = data.aws_caller_identity.current.account_id
}

# Set as the AWS_DEPLOY_ROLE_ARN variable on the GitHub "prod" environment.
output "deploy_role_arn" {
  value = aws_iam_role.deploy.arn
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}
