locals {
  # <name>-* so the deploy role and the runtime boundary cover it.
  function_name = "${var.name}-ingest"
}

resource "aws_lambda_function" "ingest" {
  function_name = local.function_name
  role          = aws_iam_role.ingest.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["x86_64"] # the image is built for linux/amd64
  memory_size   = 512
  timeout       = var.timeout

  image_config {
    command = ["ingest.main.handler"]
  }

  # Lambda writes log records as JSON lines (the handler logs with extra={...}).
  logging_config {
    log_format = "JSON"
    log_group  = aws_cloudwatch_log_group.ingest.name
  }

  environment {
    variables = {
      AWS__REGION = var.region
      AWS__BUCKET = var.bucket
      # Secrets (database) are read from this SSM path at cold start.
      SSM_PARAMETERS_PATH = var.ssm_path
    }
  }

  # The role's policy must exist before the first invoke, or the cold start can't read
  # its settings.
  depends_on = [aws_iam_role_policy.ingest]
}

resource "aws_lambda_event_source_mapping" "ingest" {
  event_source_arn = var.ingest_queue_arn
  function_name    = aws_lambda_function.ingest.arn
  batch_size       = 1 # the handler takes one company per invocation

  # Keeps ATS traffic polite and bounds the number of database connections.
  scaling_config {
    maximum_concurrency = 5
  }
}
