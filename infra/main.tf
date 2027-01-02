data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  region_acc = "${var.region}:${local.account_id}"

  # Created by infra/bootstrap. CI may create a role only with this boundary attached,
  # so every aws_iam_role in this stack must set permissions_boundary to it.
  runtime_boundary_arn = "arn:aws:iam::${local.account_id}:policy/${var.name}-runtime-boundary"

  # Read by pydantic-settings in every function: /<name>/database/host sets
  # settings.database.host (src/shared/settings/base.py).
  ssm_path     = "/${var.name}"
  ssm_path_arn = "arn:aws:ssm:${local.region_acc}:parameter${local.ssm_path}"

  # The app reads its S3 keys from the same file, so IAM and code can't drift apart.
  pipeline = yamldecode(file("${path.module}/../config/pipeline.yaml"))

  ingest_timeout = 300
}

# The one image every function runs. Created by infra/bootstrap, so CI can push an image
# before this stack applies.
data "aws_ecr_repository" "app" {
  name = var.name
}

module "sync_watchlist" {
  source = "./sync_watchlist"

  name                 = var.name
  region               = var.region
  image_uri            = "${data.aws_ecr_repository.app.repository_url}@${var.image_digest}"
  runtime_boundary_arn = local.runtime_boundary_arn
  ssm_path             = local.ssm_path
  ssm_path_arn         = local.ssm_path_arn
  bucket               = aws_s3_bucket.data
  companies_key        = local.pipeline.inputs.companies_key
  screening_key        = local.pipeline.inputs.screening_key
  profile_key          = local.pipeline.inputs.profile_key
  ingest_queue         = aws_sqs_queue.ingest
}

module "ingest" {
  source = "./ingest"

  name                 = var.name
  region               = var.region
  image_uri            = "${data.aws_ecr_repository.app.repository_url}@${var.image_digest}"
  runtime_boundary_arn = local.runtime_boundary_arn
  ssm_path             = local.ssm_path
  ssm_path_arn         = local.ssm_path_arn
  bucket               = aws_s3_bucket.data.bucket
  timeout              = local.ingest_timeout
  ingest_queue_arn     = aws_sqs_queue.ingest.arn
}
