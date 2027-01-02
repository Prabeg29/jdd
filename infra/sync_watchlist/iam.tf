# The execution role. It carries the runtime boundary from infra/bootstrap: the deploy
# role can only create a role that has it.

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Reads the company list, the screening rules and the profile from S3, syncs the list into the
# database, then sends one message per enabled company to the ingest queue.

resource "aws_iam_role" "sync_watchlist" {
  name                 = local.function_name
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume.json
  permissions_boundary = var.runtime_boundary_arn
}

data "aws_iam_policy_document" "sync_watchlist" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.sync_watchlist.arn}:*"]
  }

  statement {
    sid       = "Settings" # loaded from /<name>/ at cold start (SSM_PARAMETERS_PATH)
    actions   = ["ssm:GetParametersByPath"]
    resources = [var.ssm_path_arn, "${var.ssm_path_arn}/*"]
  }

  statement {
    sid     = "Inputs"
    actions = ["s3:GetObject"]
    resources = [
      "${var.bucket.arn}/${var.companies_key}",
      "${var.bucket.arn}/${var.screening_key}",
      "${var.bucket.arn}/${var.profile_key}",
    ]
  }

  statement {
    sid       = "IngestQueue" # sqs:SendMessage also covers SendMessageBatch
    actions   = ["sqs:SendMessage"]
    resources = [var.ingest_queue.arn]
  }
}

resource "aws_iam_role_policy" "sync_watchlist" {
  name   = local.function_name
  role   = aws_iam_role.sync_watchlist.id
  policy = data.aws_iam_policy_document.sync_watchlist.json
}
