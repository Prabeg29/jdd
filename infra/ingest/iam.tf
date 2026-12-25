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

# Fetches one company's board and stores its jobs. It has no access to inputs/ in S3.

resource "aws_iam_role" "ingest" {
  name                 = local.function_name
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume.json
  permissions_boundary = var.runtime_boundary_arn
}

data "aws_iam_policy_document" "ingest" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.ingest.arn}:*"]
  }

  statement {
    sid       = "Settings" # loaded from /<name>/ at cold start (SSM_PARAMETERS_PATH)
    actions   = ["ssm:GetParametersByPath"]
    resources = [var.ssm_path_arn, "${var.ssm_path_arn}/*"]
  }

  statement {
    sid       = "IngestQueue" # used by the event source mapping
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [var.ingest_queue_arn]
  }
}

resource "aws_iam_role_policy" "ingest" {
  name   = local.function_name
  role   = aws_iam_role.ingest.id
  policy = data.aws_iam_policy_document.ingest.json
}
