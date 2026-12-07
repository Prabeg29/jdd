# The most any runtime role (<name>-*) can ever be allowed to do. CI may create those
# roles only with this boundary attached (deploy_role.tf, RuntimeRolesWrite), so even an
# inline policy of Action "*" grants no more than this. CI can't edit this policy: it
# lives here, and the deploy role has no iam:*Policy* actions on managed policies.
#
# Keep it to what the functions and the scheduler need. A new permission in a runtime
# role's inline policy (infra/<service>/iam.tf, infra/schedules.tf) only takes effect once it is
# allowed here too.
data "aws_iam_policy_document" "runtime_boundary" {
  statement {
    sid     = "OwnLogGroups"
    actions = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [
      "arn:aws:logs:${local.region_acc}:log-group:/aws/lambda/${var.name}-*:*",
    ]
  }

  statement {
    sid     = "Parameters" # every function loads its settings from /<name>/ at cold start
    actions = ["ssm:GetParametersByPath", "ssm:GetParameter", "ssm:GetParameters"]
    resources = [
      "arn:aws:ssm:${local.region_acc}:parameter/${var.name}",
      "arn:aws:ssm:${local.region_acc}:parameter/${var.name}/*",
    ]
  }

  statement {
    sid     = "DataBucketRead" # inputs/: companies, screening rules, profile
    actions = ["s3:GetObject", "s3:ListBucket"]
    resources = [
      "arn:aws:s3:::${var.name}-${local.account_id}",
      "arn:aws:s3:::${var.name}-${local.account_id}/*",
    ]
  }

  statement {
    sid = "Queues"
    actions = [
      "sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage",
      "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility",
    ]
    resources = ["arn:aws:sqs:${local.region_acc}:${var.name}-*"]
  }

  statement {
    sid       = "InvokeFunctions" # the scheduler role
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:${local.region_acc}:function:${var.name}-*"]
  }
}

resource "aws_iam_policy" "runtime_boundary" {
  name        = "${var.name}-runtime-boundary"
  description = "Permissions boundary on every ${var.name}-* runtime role that CI creates."
  policy      = data.aws_iam_policy_document.runtime_boundary.json
}
