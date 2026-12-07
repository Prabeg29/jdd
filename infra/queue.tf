# sync_watchlist sends one message per company to <name>-ingest. A message that fails
# maxReceiveCount times moves to the dead-letter queue instead of retrying forever.
resource "aws_sqs_queue" "ingest_dlq" {
  name                      = "${var.name}-ingest-dlq"
  message_retention_seconds = 14 * 24 * 3600 # the SQS maximum, to leave time to inspect
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "ingest" {
  name = "${var.name}-ingest"
  # AWS recommends 6x the consuming function's timeout. The ingest function doesn't
  # exist yet; 300s is the timeout it is planned with.
  visibility_timeout_seconds = 6 * 300
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.ingest_dlq.arn
    maxReceiveCount     = 3
  })
}
