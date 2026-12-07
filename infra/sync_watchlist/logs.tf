# Created here rather than by Lambda on first invoke, so Terraform owns its retention.
# The name is the one Lambda writes to by default: /aws/lambda/<function name>.
resource "aws_cloudwatch_log_group" "sync_watchlist" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 7
}
