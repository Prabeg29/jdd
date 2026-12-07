locals {
  # <name>-* so the deploy role and the runtime boundary cover it.
  function_name = "${var.name}-sync-watchlist"
}

resource "aws_lambda_function" "sync_watchlist" {
  function_name = local.function_name
  role          = aws_iam_role.sync_watchlist.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["x86_64"] # the image is built for linux/amd64
  memory_size   = 512
  timeout       = 120

  image_config {
    command = ["sync_watchlist.main.handler"]
  }

  # Lambda writes log records as JSON lines (the handler logs with extra={...}).
  logging_config {
    log_format = "JSON"
    log_group  = aws_cloudwatch_log_group.sync_watchlist.name
  }

  environment {
    variables = {
      AWS__REGION           = var.region
      AWS__BUCKET           = var.bucket.bucket
      AWS__INGEST_QUEUE_URL = var.ingest_queue.url
      # Secrets (database, Anthropic, Slack) are read from this SSM path at cold start.
      SSM_PARAMETERS_PATH = var.ssm_path
    }
  }

  # The role's policy must exist before the first invoke, or the cold start can't read
  # its settings.
  depends_on = [aws_iam_role_policy.sync_watchlist]
}
