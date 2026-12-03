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

# For now CI only pushes the image. Terraform-apply permissions are added here when the
# workflow starts deploying (docs/aws-terraform-ci-plan.md, 3.4).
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
