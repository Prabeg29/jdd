locals {
  github_owner = split("/", var.github_repo)[0]
  github_name  = split("/", var.github_repo)[1]
}

data "aws_iam_policy_document" "deploy_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # The important line: only jobs in this repo that run in the "prod" environment.
    # Without it, a workflow in any GitHub repo could assume this role. GitHub issues the
    # sub with the owner and repo ids (owner@id/name@id), so a deleted-and-recreated repo
    # or a renamed account under the same names can't match.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${local.github_owner}@${var.github_owner_id}/${local.github_name}@${var.github_repo_id}:environment:${var.github_environment}"]
    }
  }
}

# Named gha-* so it never matches the <name>-* runtime roles the main stack manages.
resource "aws_iam_role" "deploy" {
  name                 = "gha-${var.name}-deploy"
  assume_role_policy   = data.aws_iam_policy_document.deploy_trust.json
  max_session_duration = 3600
}

# Pushing the image to ECR.
data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "EcrLogin" # the API doesn't support resource-level scoping
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid = "EcrPush"
    actions = [
      # push
      "ecr:BatchCheckLayerAvailability",
      "ecr:InitiateLayerUpload",
      "ecr:UploadLayerPart",
      "ecr:CompleteLayerUpload",
      "ecr:PutImage",
      # read: the workflow checks whether this commit's tag is already pushed
      "ecr:DescribeImages",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [aws_ecr_repository.app.arn]
  }
}

resource "aws_iam_role_policy" "deploy" {
  name   = "ecr-push"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

# Applying the main stack (infra/). Terraform needs every call it makes, plan-time reads
# included. Each statement is scoped to names starting with var.name, so CI can't touch
# anything else in the account. Expect to add actions here as the first applies hit
# AccessDenied: add the action, apply this stack as yourself, re-run the workflow.
data "aws_iam_policy_document" "terraform" {
  # --- Terraform state: the main stack's state and its .tflock file (use_lockfile) ----
  statement {
    sid       = "StateList"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.tfstate.arn]
  }
  statement {
    sid       = "StateReadWrite"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.tfstate.arn}/${var.name}/terraform.tfstate*"]
  }
  statement {
    sid       = "StateUnlock" # only the lock file: CI never deletes the state itself
    actions   = ["s3:DeleteObject"]
    resources = ["${aws_s3_bucket.tfstate.arn}/${var.name}/terraform.tfstate.tflock"]
  }

  # --- S3 data bucket (<name>-<account>), which holds inputs/ such as screening rules --
  statement {
    sid = "DataBucket"
    actions = [
      "s3:CreateBucket", "s3:ListBucket",
      # aws_s3_bucket reads every sub-configuration on refresh
      "s3:GetBucket*", "s3:GetAccelerateConfiguration", "s3:GetEncryptionConfiguration",
      "s3:GetLifecycleConfiguration", "s3:GetReplicationConfiguration",
      "s3:TagResource", "s3:UntagResource", "s3:ListTagsForResource",
      "s3:PutBucketTagging", "s3:PutBucketVersioning", "s3:PutEncryptionConfiguration",
      # CI could relax the bucket's own block with this, but the account-level block
      # (main.tf) still applies, and CI can't change that one.
      "s3:PutBucketPublicAccessBlock",
    ]
    resources = ["arn:aws:s3:::${var.name}-${local.account_id}"]
  }

  # --- CloudWatch Logs: one log group per function ----------------------------------
  statement {
    sid = "LogGroups"
    actions = [
      "logs:CreateLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy",
      "logs:TagResource", "logs:UntagResource", "logs:ListTagsForResource",
      "logs:TagLogGroup", "logs:UntagLogGroup", "logs:ListTagsLogGroup",
    ]
    resources = [
      "arn:aws:logs:${local.region_acc}:log-group:/aws/lambda/${var.name}-*",
      "arn:aws:logs:${local.region_acc}:log-group:/aws/lambda/${var.name}-*:*",
    ]
  }
  statement {
    sid       = "LogGroupsDescribe" # the API doesn't support resource-level scoping
    actions   = ["logs:DescribeLogGroups"]
    resources = ["*"]
  }

  # --- Lambda ------------------------------------------------------------------------
  statement {
    sid       = "Functions"
    actions   = ["lambda:*"]
    resources = ["arn:aws:lambda:${local.region_acc}:function:${var.name}-*"]
  }
  # The ingest queue's trigger. Its ARN holds a random UUID, so it is scoped by the function
  # it invokes; the tag actions don't support that condition.
  statement {
    sid = "EventSourceMappings"
    actions = [
      "lambda:CreateEventSourceMapping", "lambda:GetEventSourceMapping",
      "lambda:UpdateEventSourceMapping", "lambda:DeleteEventSourceMapping",
    ]
    resources = ["*"]
    condition {
      test     = "ArnLike"
      variable = "lambda:FunctionArn"
      values   = ["arn:aws:lambda:${local.region_acc}:function:${var.name}-*"]
    }
  }
  statement {
    sid       = "EventSourceMappingTags"
    actions   = ["lambda:ListTags", "lambda:TagResource", "lambda:UntagResource"]
    resources = ["arn:aws:lambda:${local.region_acc}:event-source-mapping:*"]
  }
  statement {
    # Creating a function from an image: Lambda reads the image as the caller and checks
    # the repository policy, which bootstrap manages (main.tf), so CI never sets it.
    sid = "FunctionImage"
    actions = [
      "ecr:DescribeRepositories", "ecr:DescribeImages", "ecr:ListTagsForResource",
      "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:GetRepositoryPolicy",
    ]
    resources = [aws_ecr_repository.app.arn]
  }

  # --- IAM: the functions' and scheduler's runtime roles (<name>-*) -------------------
  # The name prefix only limits which roles CI can touch. What those roles may do is
  # capped by the runtime boundary (runtime_boundary.tf): CI can create a role or set its
  # inline policy only if the role carries that boundary, and it can't change or remove
  # a role's boundary (no iam:PutRolePermissionsBoundary or
  # iam:DeleteRolePermissionsBoundary). Without this, CI could create a jdd-* role with
  # Action "*", run a function as it, and rewrite gha-<name>-deploy from there.
  statement {
    sid       = "RuntimeRolesWrite"
    actions   = ["iam:CreateRole", "iam:PutRolePolicy"]
    resources = ["arn:aws:iam::${local.account_id}:role/${var.name}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.runtime_boundary.arn]
    }
  }
  statement {
    sid = "RuntimeRoles"
    actions = [
      "iam:DeleteRole", "iam:GetRole", "iam:UpdateRole",
      "iam:TagRole", "iam:UntagRole", "iam:ListRoleTags",
      "iam:GetRolePolicy", "iam:DeleteRolePolicy",
      "iam:ListRolePolicies", "iam:ListAttachedRolePolicies",
      "iam:ListInstanceProfilesForRole",
    ]
    resources = ["arn:aws:iam::${local.account_id}:role/${var.name}-*"]
  }
  statement {
    sid       = "PassRuntimeRoles" # attaching a role to a function or a schedule
    actions   = ["iam:PassRole"]
    resources = ["arn:aws:iam::${local.account_id}:role/${var.name}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["lambda.amazonaws.com", "scheduler.amazonaws.com"]
    }
  }

  # --- EventBridge Scheduler (default group) -----------------------------------------
  statement {
    sid       = "Schedules"
    actions   = ["scheduler:*"]
    resources = ["arn:aws:scheduler:${local.region_acc}:schedule/default/${var.name}-*"]
  }

  # --- SSM parameters under /<name>/ ---------------------------------------------------
  # SecureStrings use the AWS-managed aws/ssm key, whose key policy already lets SSM
  # encrypt and decrypt for callers in this account, so no KMS statement.
  statement {
    sid = "Parameters"
    actions = [
      "ssm:PutParameter", "ssm:DeleteParameter", "ssm:GetParameter", "ssm:GetParameters",
      "ssm:AddTagsToResource", "ssm:RemoveTagsFromResource", "ssm:ListTagsForResource",
    ]
    resources = ["arn:aws:ssm:${local.region_acc}:parameter/${var.name}/*"]
  }
  statement {
    sid       = "ParametersDescribe" # the API doesn't support resource-level scoping
    actions   = ["ssm:DescribeParameters"]
    resources = ["*"]
  }

  # --- SQS: sync_watchlist sends one message per company to <name>-ingest --------------
  statement {
    sid       = "Queues"
    actions   = ["sqs:*"]
    resources = ["arn:aws:sqs:${local.region_acc}:${var.name}-*"]
  }
}

resource "aws_iam_role_policy" "terraform" {
  name   = "terraform-apply"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.terraform.json
}
